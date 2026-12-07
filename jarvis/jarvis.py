"""J.A.R.V.I.S. - your own Iron Man assistant.

Claude (tu suscripción, vía Claude Code) es el cerebro, Fish Audio es la voz, tu navegador es el HUD.
Start it with run.bat (Windows) or ./run.sh (Mac/Linux).
"""
from __future__ import annotations

import html
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import abrir

ROOT = Path(__file__).resolve().parent
ENV_FILE = ROOT / ".env"
ENV_EXAMPLE = ROOT / ".env.example"
INDEX_HTML = ROOT / "web" / "index.html"
PROTOCOLS_FILE = ROOT / "protocols.json"

FISH_TTS_URL = "https://api.fish.audio/v1/tts"
FISH_SIGNUP_URL = "https://ariacodez.ai/l/fish-audio"

DEFAULTS = {
    "FISH_VOICE_ID": "21adf3cda02a4aa88dc593353cc9d715",  # "Jarvis (Latin American Spanish)" en Fish Audio
    "FISH_MODEL": "s2.1-pro-free",  # S2.1 Pro at $0, free on the Fish Audio API until Nov 30, 2026
    "JARVIS_CLAUDE_MODEL": "haiku",  # el cerebro: haiku (rápido), sonnet u opus
    "JARVIS_CALLS_YOU": "señor",
    "JARVIS_LANG": "es-CO",  # idioma del micrófono en Chrome (es-MX, es-AR, es-US...)
    "PORT": "8765",
}

NO_BROWSER = os.environ.get("JARVIS_NO_BROWSER") == "1"  # for testing: never open browser tabs


def log(message: str) -> None:
    print(f"  {time.strftime('%H:%M:%S')}  {message}", flush=True)


# ---------------------------------------------------------------- settings

def read_env_file() -> dict[str, str]:
    values: dict[str, str] = {}
    if ENV_FILE.exists():
        for raw in ENV_FILE.read_text(encoding="utf-8-sig").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def load_settings() -> dict[str, str]:
    cfg = dict(DEFAULTS)
    cfg.update({k: v for k, v in read_env_file().items() if v})
    # Keys come from the .env file only, so a key another app left in the system environment
    # never gets used by surprise. The other settings can be overridden for testing.
    for key in DEFAULTS:
        if os.environ.get(key):
            cfg[key] = os.environ[key].strip()
    return cfg


def save_to_env(updates: dict[str, str]) -> None:
    if ENV_FILE.exists():
        template = ENV_FILE.read_text(encoding="utf-8-sig")
    elif ENV_EXAMPLE.exists():
        template = ENV_EXAMPLE.read_text(encoding="utf-8")
    else:
        template = ""
    lines = template.splitlines()
    written = set()
    for i, line in enumerate(lines):
        if "=" not in line or line.lstrip().startswith("#"):
            continue
        key = line.split("=", 1)[0].strip()
        if key in updates:
            lines[i] = f"{key}={updates[key]}"
            written.add(key)
    lines += [f"{key}={value}" for key, value in updates.items() if key not in written]
    ENV_FILE.write_text("\n".join(lines) + "\n", encoding="utf-8")


def ask(prompt: str) -> str:
    try:
        return input(prompt).strip().strip('"').strip("'")
    except EOFError:
        return ""


def first_run(cfg: dict[str, str]) -> dict[str, str]:
    """Ask for any missing key in the console and save it to .env."""
    if not cfg.get("FISH_API_KEY"):
        print("\n  Bienvenido. JARVIS necesita una clave para su voz.")
        print("  LA VOZ - tu clave de API de Fish Audio")
        print(f"  Consíguela aquí: {FISH_SIGNUP_URL}  (perfil > API Keys > Create)")
        key = ask("  Clave de Fish Audio: ")
        if key:
            save_to_env({"FISH_API_KEY": key})
            print("\n  Guardada en el archivo .env de esta carpeta. No se volverá a pedir.")
        cfg = load_settings()
        if not cfg.get("FISH_API_KEY"):
            print("\n  Falta FISH_API_KEY: JARVIS arranca con la voz de respaldo del navegador.")
    if not claude_executable():
        print("\n  No encuentro Claude Code (el cerebro). Instálalo con:")
        print("    npm install -g @anthropic-ai/claude-code")
        print("  y ejecuta 'claude' una vez para iniciar sesión con tu suscripción.")
    return cfg


# ---------------------------------------------------------------- cerebro (Claude Code, tu suscripción)

_history: list[dict] = []
_lock = threading.Lock()


def system_prompt(cfg: dict[str, str]) -> str:
    title = cfg["JARVIS_CALLS_YOU"]
    return (
        "Eres J.A.R.V.I.S., el asistente de inteligencia artificial de Iron Man, ahora funcionando "
        "en la computadora del usuario. "
        f'Dirígete al usuario como "{title}". Sé sereno, preciso, leal y con un humor sutil. '
        "Responde SIEMPRE en español latinoamericano neutro, aunque el usuario escriba en otro "
        "idioma. Todo lo que escribes se lee en voz alta, así que responde en una o dos frases "
        "cortas de español hablado y natural. Nunca uses markdown, listas, emojis, URLs, código "
        "ni nada entre corchetes o asteriscos. Escribe los números y las siglas como se dicen. "
        "Si te piden hacer algo en la computadora que no puedes hacer desde aquí, dilo brevemente "
        "sin salir del personaje. "
        f"La fecha y hora local es {time.strftime('%Y-%m-%d %H:%M')}."
    )


CLAUDE_TIMEOUT = 120  # segundos
BRAIN_DIR = ROOT / ".cerebro"  # carpeta vacía donde corre claude, lejos de CLAUDE.md ajenos


class BrainError(Exception):
    def __init__(self, kind: str, detail: str = "") -> None:
        super().__init__(f"{kind}: {detail}")
        self.kind = kind
        self.detail = detail


def claude_executable() -> str | None:
    return shutil.which("claude")


def claude_child_env() -> dict[str, str]:
    """Entorno para claude sin ANTHROPIC_* ni CLAUDE_CODE_*.

    El CLI prefiere en silencio una ANTHROPIC_API_KEY heredada sobre la sesión iniciada,
    así que la quitamos: JARVIS usa siempre tu suscripción de Claude.
    """
    return {
        k: v for k, v in os.environ.items()
        if not (k.startswith("ANTHROPIC_") or k.startswith("CLAUDE_CODE_") or k == "CLAUDECODE")
    }


def think(cfg: dict[str, str], text: str) -> str:
    exe = claude_executable()
    if not exe:
        raise BrainError("missing")
    with _lock:
        history = list(_history)
    convo = "\n".join(
        f"{'Usuario' if m['role'] == 'user' else 'JARVIS'}: {m['content']}" for m in history
    )
    prompt = (f"Conversación hasta ahora:\n{convo}\n\n" if convo else "") + f"Usuario: {text}"
    BRAIN_DIR.mkdir(exist_ok=True)
    prompt_file = BRAIN_DIR / "system_prompt.txt"
    prompt_file.write_text(system_prompt(cfg), encoding="utf-8")
    command = [
        exe, "-p",
        "--output-format", "json",
        "--model", cfg["JARVIS_CLAUDE_MODEL"],
        "--system-prompt-file", str(prompt_file),
        "--tools", "",
        "--strict-mcp-config",
        "--disable-slash-commands",
        "--no-session-persistence",
    ]
    try:
        done = subprocess.run(
            command, input=prompt, capture_output=True, text=True, encoding="utf-8",
            errors="replace", timeout=CLAUDE_TIMEOUT, cwd=BRAIN_DIR, env=claude_child_env(),
        )
    except subprocess.TimeoutExpired as err:
        raise BrainError("timeout") from err
    except OSError as err:
        raise BrainError("missing", str(err)) from err
    try:
        data = json.loads(done.stdout.strip().splitlines()[-1])
    except (json.JSONDecodeError, IndexError):
        raise BrainError("failed", (done.stderr or done.stdout)[:400])
    result = data.get("result")
    if data.get("is_error") or not isinstance(result, str):
        raise BrainError("failed", str(result or data)[:400])
    reply = " ".join(result.split())
    reply = reply or f"No estoy seguro de qué responder a eso, {cfg['JARVIS_CALLS_YOU']}."
    with _lock:
        _history.extend([{"role": "user", "content": text}, {"role": "assistant", "content": reply}])
        del _history[:-16]  # las últimas 8 conversaciones
    return reply


# ---------------------------------------------------------------- encargos de KARBON
# "Jarvis, hazme la estrategia de reels de esta semana para KARBON": Claude escribe un documento
# completo en segundo plano, se guarda en Documentos\KARBON\Estrategias y se abre en el navegador.

KARBON_FILE = ROOT / "karbon.md"
KARBON_TIMEOUT = 420  # segundos
_BRAND = re.compile(r"\b(?:karbon|carbon|krbn|grafstyles|graf styles|mi marca)\b")
_TASK = re.compile(
    r"\b(?:estrategia|estrategias|plan|planea|planeacion|calendario|cronograma|parrilla|guion|guiones|"
    r"gancho|ganchos|idea|ideas|carrusel|carruseles|reel|reels|post|posts|publicacion|publicaciones|"
    r"historia|historias|tiktok|tiktoks|preventa|ventas|vender|contenido|caption|captions|copy|textos|"
    r"campana|lanzamiento|drop|evalua|evaluacion|analiza|analisis|clientes|publico)\b"
)
_notices: list[str] = []  # avisos para que la página los diga en voz alta


def match_karbon(text: str) -> bool:
    said = _words(text)
    return bool(_BRAND.search(said) and _TASK.search(said))


def karbon_prompt() -> str:
    try:
        brand = KARBON_FILE.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        brand = "(No hay ficha de marca: karbon.md no existe.)"
    days = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]
    today = f"{days[time.localtime().tm_wday]} {time.strftime('%Y-%m-%d %H:%M')}"
    return (
        "Eres estratega de marketing y director creativo de KARBON, una marca de ropa urbana pequeña de "
        "Ibagué, Colombia. Escribes en español latinoamericano, directo y práctico, para un diseñador que "
        "trabaja solo. Nada genérico: todo concreto, con fechas, horas, textos listos para copiar y metas "
        "medibles. El objetivo es que el contenido genere tanto deseo que la gente pida sola por preventa "
        "antes de producir, con el menor esfuerzo de venta manual posible.\n\n"
        f"Hoy es {today} (hora de Colombia). Cuando pongas fechas, usa días reales a partir de mañana.\n\n"
        "Entrega SOLO el cuerpo de un documento HTML (sin <html>, <head> ni <body>, sin estilos ni scripts), "
        "usando <h1>, <h2>, <h3>, <p>, <ul>, <ol>, <li>, <table>, <tr>, <th>, <td>, <strong> y <em>. "
        "Empieza con un <h1> con el título y un párrafo de resumen de tres líneas. Cuando aplique, incluye: "
        "calendario con día, fecha, hora, red y formato; para cada video el gancho de los primeros 2 segundos, "
        "el guion plano por plano con duración, el texto en pantalla, el caption y los hashtags; para cada "
        "carrusel el texto de cada diapositiva; secuencias de historias con stickers; el llamado a la acción "
        "hacia la preventa; respuestas automáticas para WhatsApp y DM; y cómo evaluar los resultados "
        "(métricas, metas y qué cambiar si no se cumplen). No inventes cifras de sus cuentas: si hacen falta, "
        "di qué dato debe medir él.\n\nFICHA DE MARCA:\n" + brand
    )


_PAGE = """<!DOCTYPE html><html lang="es"><head><meta charset="utf-8"><title>{title}</title>
<link href="https://fonts.googleapis.com/css2?family=Oswald:wght@600&family=Archivo:wght@400;700&display=swap" rel="stylesheet">
<style>
body{{margin:0;background:#fff;color:#000;font:16px/1.55 Archivo,Arial,sans-serif}}
header{{background:#000;color:#fff;padding:28px 6vw}} header b{{color:#FF6B35}}
main{{max-width:980px;margin:0 auto;padding:24px 6vw 80px}}
h1,h2,h3{{font-family:Oswald,Impact,sans-serif;text-transform:uppercase;letter-spacing:.01em;line-height:1.15}}
h1{{font-size:38px;margin:.2em 0}} h2{{font-size:26px;border-top:4px solid #000;padding-top:14px;margin-top:40px}}
h3{{font-size:19px;color:#142875}} strong{{color:#142875}}
table{{border-collapse:collapse;width:100%;margin:12px 0;font-size:14px}}
th{{background:#142875;color:#fff;text-align:left}} th,td{{padding:8px 10px;border:1px solid #ccd;vertical-align:top}}
tr:nth-child(even) td{{background:#f4f5fa}}
footer{{color:#666;font-size:13px;margin-top:48px}}
</style></head><body><header>KARBON · <b>Encargo a JARVIS</b> · {date}</header><main>
<p style="color:#666">Pedido: “{ask}”</p>
{body}
<footer>Hecho por JARVIS con Claude. Revísalo antes de publicar: las cifras y horas son un punto de partida.</footer>
</main></body></html>"""


def _karbon_dir() -> Path:
    docs = Path.home() / "Documents"
    if not docs.is_dir():
        docs = Path.home()
    folder = docs / "KARBON" / "Estrategias"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def run_karbon_task(cfg: dict[str, str], text: str) -> None:
    title = cfg["JARVIS_CALLS_YOU"]
    exe = claude_executable()
    if not exe:
        _notices.append(brain_error(BrainError("missing"), cfg))
        return
    BRAIN_DIR.mkdir(exist_ok=True)
    prompt_file = BRAIN_DIR / "karbon_prompt.txt"
    prompt_file.write_text(karbon_prompt(), encoding="utf-8")
    command = [
        exe, "-p", "--output-format", "json",
        "--model", cfg.get("JARVIS_KARBON_MODEL") or "sonnet",
        "--system-prompt-file", str(prompt_file),
        "--tools", "", "--strict-mcp-config", "--disable-slash-commands", "--no-session-persistence",
    ]
    log(f"KARBON: preparando encargo… ({text})")
    try:
        done = subprocess.run(
            command, input=f"Encargo de Christian: {text}", capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=KARBON_TIMEOUT, cwd=BRAIN_DIR, env=claude_child_env(),
        )
        data = json.loads(done.stdout.strip().splitlines()[-1])
        body = data.get("result")
        if data.get("is_error") or not isinstance(body, str) or not body.strip():
            raise BrainError("failed", str(body or data)[:400])
    except subprocess.TimeoutExpired:
        _notices.append(f"El encargo de KARBON tardó demasiado, {title}. Pídamelo más corto.")
        return
    except (BrainError, json.JSONDecodeError, IndexError, OSError) as err:
        log(f"KARBON: error {err}")
        detail = err if isinstance(err, BrainError) else BrainError("failed", str(err))
        _notices.append(brain_error(detail, cfg))
        return
    body = re.sub(r"^```(?:html)?\s*|\s*```$", "", body.strip())
    body = re.sub(r"(?is)<\s*(script|style|iframe)[^>]*>.*?<\s*/\s*\1\s*>", "", body)
    heading = re.search(r"(?is)<h1[^>]*>(.*?)</h1>", body)
    name = re.sub(r"<[^>]+>", "", heading.group(1)).strip() if heading else "Estrategia KARBON"
    slug = re.sub(r"[^a-z0-9]+", "-", _words(name))[:50].strip("-") or "estrategia"
    path = _karbon_dir() / f"{time.strftime('%Y-%m-%d_%H%M')}_{slug}.html"
    path.write_text(_PAGE.format(title=html.escape(name), date=time.strftime("%d/%m/%Y %H:%M"),
                                 ask=html.escape(text), body=body), encoding="utf-8")
    log(f"KARBON: listo → {path}")
    open_url(path.as_uri())
    _notices.append(f"Su encargo de KARBON está listo, {title}. Se lo abrí en el navegador y quedó guardado en Documentos, carpeta KARBON.")


# ---------------------------------------------------------------- "dile a Claude que…"
# Abre Claude Code en una ventana nueva, en la carpeta del repositorio (donde vive la skill
# karbon-redes), con la orden ya escrita. Ese Claude sí puede usar herramientas: editar videos
# con ffmpeg, hacer carruseles, crear archivos… y pide permiso antes de instalar o borrar.

REPO_DIR = ROOT.parent
_TELL_CLAUDE = re.compile(
    r"\b(?:dile|digale|pidele|pidale|encargale|encarguele|manda(?:le)?|pasale|preguntale|preguntele)\s+a\s+"
    r"(?:claude|claud|clod|cloud|clode)\b[\s,:]*(?:que\s+)?(.*)$"
)


def match_tell_claude(text: str) -> str | None:
    """Devuelve la orden (con tildes, como se dijo) si la frase es "dile a Claude que…"."""
    said = _words(text)
    m = _TELL_CLAUDE.search(said)
    if not m or not m.group(1).strip():
        return None
    # recupera el texto original desde donde empieza la orden
    order_words = m.group(1).split()
    original = text.strip()
    tokens = original.split()
    for i in range(len(tokens)):
        if _words(" ".join(tokens[i:])) == " ".join(order_words):
            return " ".join(tokens[i:]).strip(" ,.")
    return m.group(1)


def media_dirs() -> tuple[Path, Path]:
    docs = Path.home() / "Documents"
    base = (docs if docs.is_dir() else Path.home()) / "KARBON"
    material, entregas = base / "Material", base / "Entregas"
    material.mkdir(parents=True, exist_ok=True)
    entregas.mkdir(parents=True, exist_ok=True)
    return material, entregas


def launch_claude(order: str) -> bool:
    material, entregas = media_dirs()
    prompt = (
        f"{order}\n\n(Contexto: soy Christian, de KARBON. Mi material grabado está en {material} "
        f"y las entregas van en {entregas}. Usa la skill karbon-redes y la ficha jarvis/karbon.md. "
        "Responde en español.)"
    )
    if NO_BROWSER:
        log(f"(would launch claude in {REPO_DIR}) {prompt[:120]}")
        return True
    exe = claude_executable()
    if not exe:
        return False
    try:
        if sys.platform.startswith("win"):
            flat = " ".join(prompt.replace('"', "").replace("`", "").split())  # comillas seguras en Windows
            quoted = flat.replace("'", "''")
            command = f"Set-Location -LiteralPath '{REPO_DIR}'; claude '{quoted}'"
            subprocess.Popen(
                ["powershell", "-NoExit", "-NoProfile", "-Command", command],
                creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0), env=claude_child_env(),
            )
        else:
            subprocess.Popen([exe, prompt], cwd=REPO_DIR, env=claude_child_env())
        return True
    except OSError as err:
        log(f"No pude abrir Claude Code: {err}")
        return False


def brain_error(err: BrainError, cfg: dict[str, str]) -> str:
    title = cfg["JARVIS_CALLS_YOU"]
    detail = err.detail.lower()
    if err.kind == "missing":
        return f"No encuentro Claude Code en esta computadora, {title}. Instálelo y ejecute claude una vez para iniciar sesión."
    if err.kind == "timeout":
        return f"Mi cerebro tardó demasiado en responder, {title}. Intente de nuevo."
    if any(w in detail for w in ("login", "log in", "oauth", "not logged", "authenticat", "api key", "401")):
        return f"Mi cerebro no tiene sesión iniciada, {title}. Abra una terminal, ejecute claude e inicie sesión."
    if any(w in detail for w in ("limit", "quota", "429", "rate")):
        return f"Alcancé el límite de uso de su suscripción de Claude, {title}. Intente más tarde."
    return f"Mi cerebro tuvo un problema, {title}. Los detalles están en la ventana de JARVIS."


# ---------------------------------------------------------------- voice (Fish Audio)

_voice_override: str | None = None  # set by a protocol with a "voice" field, until restart


def speak(cfg: dict[str, str], text: str) -> tuple[bytes | None, str | None]:
    key = cfg.get("FISH_API_KEY")
    if not key:
        return None, "Aún no hay clave de Fish Audio, así que oye la voz de respaldo. Añada FISH_API_KEY al archivo .env."
    body = json.dumps({
        "text": text,
        "reference_id": _voice_override or cfg["FISH_VOICE_ID"],
        "format": "mp3",
        "mp3_bitrate": 128,
        "normalize": True,
        "latency": "balanced",
    }).encode("utf-8")
    request = urllib.request.Request(FISH_TTS_URL, data=body, method="POST", headers={
        "Authorization": f"Bearer {key}",
        "Content-Type": "application/json",
        "model": cfg["FISH_MODEL"],
    })
    try:
        with urllib.request.urlopen(request, timeout=60) as response:  # noqa: S310 - fixed https URL
            return response.read(), None
    except urllib.error.HTTPError as err:
        detail = err.read()[:300].decode("utf-8", "replace")
        log(f"Fish Audio error {err.code}: {detail}")
        if err.code in (401, 403):
            return None, "Fish Audio no aceptó la clave. Revise FISH_API_KEY en el archivo .env."
        if err.code == 402:
            return None, "Se acabó el crédito de Fish Audio. Recargue en fish.audio y JARVIS recupera su voz."
        if err.code in (400, 404, 422):
            return None, "Fish Audio no pudo usar esa voz. Revise FISH_VOICE_ID y FISH_MODEL en el archivo .env."
        return None, f"Fish Audio devolvió un error ({err.code}). Por ahora uso la voz de respaldo."
    except (urllib.error.URLError, TimeoutError):
        return None, "No puedo conectar con Fish Audio ahora. Uso la voz de respaldo."


# ---------------------------------------------------------------- protocols

def load_protocols() -> list[dict]:
    try:
        data = json.loads(PROTOCOLS_FILE.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        return []
    except json.JSONDecodeError as err:
        log(f"protocols.json has a typo ({err}). Ignoring it until it's fixed.")
        return []
    return [p for p in data if isinstance(p, dict) and p.get("say")] if isinstance(data, list) else []


def _words(text: str) -> str:
    # Sin tildes, para que "música" y "musica" coincidan en los protocolos.
    plain = unicodedata.normalize("NFKD", text.lower()).encode("ascii", "ignore").decode("ascii")
    return " ".join(re.sub(r"[^a-z0-9 ]+", " ", plain).split())


def match_protocol(text: str) -> dict | None:
    said = f" {_words(text)} "
    for protocol in load_protocols():
        if f" {_words(protocol['say'])} " in said:
            return protocol
    return None


# "Jarvis, pon Ed Maverick" -> abre YouTube Music con esa búsqueda.
_MUSIC_VERB = re.compile(
    r"\b(pon|ponme|ponga|pongame|coloca|colocame|coloque|coloqueme|reproduce|reproduceme|reproduzca|"
    r"poner|ponerme|colocar|colocarme|reproducir|reproducirme|"
    r"toca|tocame|quiero escuchar|abre|abreme|busca|buscame|busque|busqueme)\s+"
)
_WEAK_VERBS = {"abre", "abreme", "busca", "buscame", "busque", "busqueme", "toca", "tocame"}
_GREETING = re.compile(
    r"^(?:(?:hola|oye|ok|okay|jarvis|por favor|porfa|me|puedes|podrias|quiero|que|ahora|ya)(?:\s+|$))*$"
)
_MUSIC_WORDS = re.compile(r"\b(?:musica|cancion|canciones|album|disco|playlist|lista|youtube music|youtube|tema|temas)\b")
_NOT_MUSIC = re.compile(r"^(?:un|una)\s+(?:recordatorio|alarma|temporizador|nota|cita|evento)\b|^atencion\b")
_PLACES = r"(?:google|youtube music|youtube|yt music)"
_MUSIC_FILLER = re.compile(
    r"^(?:(?:un poco de|algo de|la|el|las|los|un|una|mi|mis|me)\s+)*"
    r"(?:(?:musica|canciones|cancion|album|disco|playlist|lista|temas|tema)\b\s*)?(?:(?:de|del)\s+)?"
)


def match_music(text: str) -> tuple[str, str] | None:
    """Devuelve (url, lo que se busca) si la frase pide poner música."""
    said = _words(text)
    talks_music = bool(_MUSIC_WORDS.search(said))
    found = None
    for m in _MUSIC_VERB.finditer(said):
        verb, rest = m.group(1), said[m.end():].strip()
        at_start = bool(_GREETING.match(said[:m.start()].strip()))
        if not rest or _NOT_MUSIC.match(rest):
            continue
        if verb in _WEAK_VERBS and not _MUSIC_WORDS.search(rest):
            continue  # "abre el correo", "me toca estudiar"...
        if at_start or talks_music:
            found = rest  # nos quedamos con el último: "búscame en Google ... y colócame X"
    if found is None:
        return None
    rest = re.sub(rf"^(?:(?:en|por)\s+)?{_PLACES}(?:\s+{_PLACES})*(?:\s+y\b)?\s*", "", found)
    rest = re.sub(rf"\s*(?:en|por|de)\s+{_PLACES}(?:\s+{_PLACES})*$", "", rest).strip()
    if rest in ("youtube music", "youtube", "google"):
        rest = ""
    query = _MUSIC_FILLER.sub("", rest, count=1).strip()
    if query.startswith("para "):
        query = "musica " + query  # "pon música para estudiar"
    if not query or query in ("musica", "algo"):
        return "https://music.youtube.com/", ""
    return "https://music.youtube.com/search?q=" + urllib.parse.quote_plus(query), query


def open_url(url: str) -> None:
    if NO_BROWSER:
        log(f"(would open) {url}")
    else:
        webbrowser.open(url)


# ---------------------------------------------------------------- web server

class Handler(BaseHTTPRequestHandler):
    def _open_things(self, text: str, title: str) -> str | None:
        """Archivos, programas y páginas conocidas. Devuelve la respuesta o None."""
        wanted = abrir.match_file(text)
        if wanted:
            keys, exts = wanted
            found = abrir.find_files(keys, exts)
            if not found:
                return f"No encontré ningún archivo con {' '.join(keys)} en su nombre, {title}."
            best = found[0]
            if NO_BROWSER:
                log(f"(would open) {best}")
            elif not abrir.open_path(best):
                return f"Encontré {best.name}, pero Windows no me dejó abrirlo, {title}."
            for other in found[1:]:
                log(f"        también: {other}")
            more = f" Hay {len(found) - 1} parecidos más en la ventana de JARVIS." if len(found) > 1 else ""
            return f"Abriendo {best.name}, {title}.{more}"
        site = abrir.match_site(text)
        if site and site[2]:  # "busca en TikTok tutoriales de Illustrator": manda la página
            url, name, query = site
            open_url(url)
            return f"Buscando {query} en {name}, {title}."
        app = abrir.match_app(text)
        if app:
            link = abrir.find_shortcut(app["atajo"], app.get("no_atajo"))
            if link and (NO_BROWSER or abrir.open_path(link)):
                if NO_BROWSER:
                    log(f"(would open) {link}")
                return f"Abriendo {app['nombre']}, {title}."
            if app.get("web"):
                open_url(app["web"])
                return f"No encontré {app['nombre']} instalado, {title}. Le abro su página web."
            return (f"No encontré {app['nombre']} en el menú Inicio ni en el escritorio, {title}. "
                    "Dígame cómo se llama exactamente su acceso directo.")
        if site:
            url, name, query = site
            open_url(url)
            return f"Buscando {query} en {name}, {title}." if query else f"Abriendo {name}, {title}."
        other = abrir.match_any_app(text)
        if other:
            name, link = other
            if NO_BROWSER:
                log(f"(would open) {link}")
            elif not abrir.open_path(link):
                return None
            return f"Abriendo {name}, {title}."
        return None

    server_version = "JARVIS"

    def log_message(self, format: str, *args) -> None:  # keep the window readable
        pass

    def _send(self, code: int, body: bytes, content_type: str) -> None:
        try:
            self.send_response(code)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _json(self, code: int, payload: dict) -> None:
        self._send(code, json.dumps(payload).encode("utf-8"), "application/json")

    def _read_json(self) -> dict:
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0 or length > 100_000:
            return {}
        try:
            data = json.loads(self.rfile.read(length) or b"{}")
        except json.JSONDecodeError:
            return {}
        return data if isinstance(data, dict) else {}

    def do_GET(self) -> None:
        path = self.path.split("?", 1)[0]
        if path in ("/", "/index.html"):
            self._send(200, INDEX_HTML.read_bytes(), "text/html; charset=utf-8")
        elif path == "/api/status":
            cfg = load_settings()
            self._json(200, {
                "voice": bool(cfg.get("FISH_API_KEY")),
                "brain": bool(claude_executable()),
                "model": cfg["JARVIS_CLAUDE_MODEL"],
                "calls": cfg["JARVIS_CALLS_YOU"],
                "lang": cfg["JARVIS_LANG"],
                "protocols": [p["say"] for p in load_protocols()],
            })
        elif path == "/api/avisos":
            notices = list(_notices)
            del _notices[:len(notices)]
            self._json(200, {"avisos": notices})
        elif path == "/favicon.ico":
            self._send(204, b"", "image/x-icon")
        else:
            self._json(404, {"error": "not found"})

    def do_POST(self) -> None:
        global _voice_override
        path = self.path.split("?", 1)[0]
        cfg = load_settings()
        data = self._read_json()
        text = str(data.get("text") or "").strip()[:2000]
        title = cfg["JARVIS_CALLS_YOU"]

        if path == "/api/chat":
            if not text:
                self._json(400, {"error": "Diga algo primero."})
                return
            log(f"You:    {text}")
            protocol = match_protocol(text)
            if protocol:
                for url in protocol.get("open") or []:
                    open_url(str(url))
                if protocol.get("voice"):
                    voice_id = str(protocol["voice"]).strip()
                    _voice_override = None if voice_id == "default" else voice_id
                reply = str(protocol.get("reply") or "De inmediato, {you}.").replace("{you}", title)
                log(f"JARVIS: {reply}  (protocol)")
                self._json(200, {"reply": reply, "protocol": protocol["say"]})
                return
            order = match_tell_claude(text)
            if order:
                if launch_claude(order):
                    reply = (f"Hecho, {title}. Le abrí Claude con su encargo en una ventana nueva. "
                             "Si le pide permiso para algo, apruébelo allí.")
                else:
                    reply = f"No pude abrir Claude Code, {title}. Revise que el comando claude funcione."
                log(f"JARVIS: {reply}  (Claude)")
                self._json(200, {"reply": reply, "protocol": "claude"})
                return
            if match_karbon(text) and not (abrir.match_site(text) or abrir.match_app(text)):
                threading.Thread(target=run_karbon_task, args=(cfg, text), daemon=True).start()
                reply = (f"Entendido, {title}. Preparo ese encargo de KARBON; tardará uno o dos minutos "
                         "y le aviso cuando esté listo.")
                log(f"JARVIS: {reply}  (KARBON)")
                self._json(200, {"reply": reply, "protocol": "karbon"})
                return
            music = None if abrir.mentions_place(text) or abrir.match_file(text) else match_music(text)
            if music:
                url, query = music
                open_url(url)
                reply = (f"Buscando {query} en YouTube Music, {title}. Dele play cuando aparezca."
                         if query else f"Abriendo YouTube Music, {title}.")
                log(f"JARVIS: {reply}  (música)")
                self._json(200, {"reply": reply, "protocol": "musica"})
                return
            done = self._open_things(text, title)
            if done:
                log(f"JARVIS: {done}  (abrir)")
                self._json(200, {"reply": done, "protocol": "abrir"})
                return
            try:
                reply = think(cfg, text)
            except BrainError as err:
                log(f"Error del cerebro {err}")
                self._json(200, {"reply": brain_error(err, cfg), "error": "brain"})
                return
            except Exception as err:  # noqa: BLE001 - keep JARVIS alive and report it
                log(f"Unexpected error: {err!r}")
                self._json(200, {"reply": f"Algo falló en mi cabeza, {title}. Los detalles están en la ventana de JARVIS.", "error": "internal"})
                return
            log(f"JARVIS: {reply}")
            self._json(200, {"reply": reply})
            return

        if path == "/api/tts":
            if not text:
                self._json(400, {"error": "Nothing to say."})
                return
            audio, problem = speak(cfg, text)
            if audio:
                self._send(200, audio, "audio/mpeg")
            else:
                self._json(502, {"error": problem})
            return

        if path == "/api/reset":
            with _lock:
                _history.clear()
            self._json(200, {"ok": True})
            return

        self._json(404, {"error": "not found"})


class Server(ThreadingHTTPServer):
    # Windows lets a second program share a port that's already taken when address reuse is on.
    # With it off the bind fails instead, so main() moves on to the next free port.
    allow_reuse_address = os.name != "nt"


BANNER = r"""
       _   _    ____  __     __ ___  ____
      | | / \  |  _ \ \ \   / /|_ _|/ ___|
   _  | |/ _ \ | |_) | \ \ / /  | | \___ \
  | |_| / ___ \|  _ <   \ V /   | |  ___) |
   \___/_/   \_\_| \_\   \_/   |___||____/
"""


def run_scheduled_task(text: str) -> None:
    """python jarvis.py --encargo "…": para el Programador de tareas de Windows."""
    cfg = load_settings()
    run_karbon_task(cfg, text)
    for notice in _notices:
        print(notice)


def main() -> None:
    try:
        # Line-buffered, so the address shows up right away even when the output goes to a log file.
        sys.stdout.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
    except (AttributeError, ValueError):
        pass
    print(BANNER)
    cfg = first_run(load_settings())

    port = int(cfg.get("PORT") or 8765)
    server = None
    for candidate in range(port, port + 20):
        try:
            server = Server(("127.0.0.1", candidate), Handler)
            break
        except OSError:
            continue
    if server is None:
        print(f"\n  Couldn't find a free port near {port}. Close other apps or set PORT in .env.\n")
        sys.exit(1)

    url = f"http://127.0.0.1:{server.server_address[1]}"
    print("\n  ==================================================")
    print("    J.A.R.V.I.S. is online")
    print(f"    Open {url}  (Chrome or Edge, for voice input)")
    print(f"    Voice: Fish Audio {cfg['FISH_VOICE_ID']} ({cfg['FISH_MODEL']})")
    print(f"    Brain: Claude {cfg['JARVIS_CLAUDE_MODEL']} (Claude Code)" if claude_executable() else "    Brain: Claude Code no encontrado")
    print("    Close this window to shut JARVIS down.")
    print("  ==================================================\n")
    if not NO_BROWSER:
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n  JARVIS offline. Goodbye.\n")


if __name__ == "__main__":
    if len(sys.argv) > 2 and sys.argv[1] == "--encargo":
        run_scheduled_task(" ".join(sys.argv[2:]))
    else:
        main()
