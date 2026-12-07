"""Abrir páginas, programas y archivos del portátil por voz (sin pasar por Claude)."""

from __future__ import annotations

import json
import os
import re
import sys
import time
import unicodedata
import urllib.parse
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SITES_FILE = ROOT / "sitios.json"


def words(text: str) -> str:
    plain = unicodedata.normalize("NFKD", text.lower()).encode("ascii", "ignore").decode("ascii")
    return " ".join(re.sub(r"[^a-z0-9 ]+", " ", plain).split())


_VERBS = (
    r"pon|ponme|ponga|pongame|coloca|colocame|coloque|coloqueme|"
    r"busca|buscame|busque|busqueme|buscar|encuentra|encuentrame|abre|abreme|abrir|"
    r"muestrame|muestra|ensename|quiero ver|entra a|entra en|ve a|llevame a|inicia|ejecuta|lanza"
)
_VERB = re.compile(rf"\b({_VERBS})\b\s*")
_STOP = set("a al de del el la las los lo un una unos unas mi mis me en por para que se llama llamado "
            "y o con sobre algo algun alguna favor porfa jarvis tu su".split())


# ---------------------------------------------------------------- páginas

def load_sites() -> list[dict]:
    try:
        data = json.loads(SITES_FILE.read_text(encoding="utf-8-sig"))
    except (FileNotFoundError, json.JSONDecodeError):
        return []
    return [s for s in data if isinstance(s, dict) and s.get("dice") and s.get("inicio")]


def match_site(text: str) -> tuple[str, str, str] | None:
    """(url, nombre de la página, búsqueda) si la frase pide abrir o buscar en una página conocida."""
    said = words(text)
    verb = _VERB.search(said)
    if not verb:
        return None
    for site in load_sites():
        aliases = sorted((words(a) for a in site["dice"]), key=len, reverse=True)
        hit = next((a for a in aliases if re.search(rf"\b{re.escape(a)}\b", said)), None)
        if not hit:
            continue
        rest = said[verb.end():]
        rest = re.sub(rf"\b(?:en|de|desde|a|por)?\s*(?:la pagina de\s+|el sitio de\s+)?{re.escape(hit)}\b", " ", rest)
        rest = re.sub(rf"\b(?:{_VERBS})\b", " ", rest)
        rest = re.sub(r"^\s*(?:(?:y|me|con|sobre|algo de|la pagina|el sitio|la app)\s+)*", "", rest)
        rest = re.sub(r"\s+(?:y|por favor|porfa)\s*$", "", rest)
        drop = {words(w) for w in site.get("quitar") or []}
        query = " ".join(w for w in rest.split() if w not in drop)
        if query and site.get("buscar"):
            url = site["buscar"].replace("{q}", urllib.parse.quote_plus(query))
            return url, site.get("nombre", hit), query
        return site["inicio"], site.get("nombre", hit), ""
    return None


def mentions_place(text: str) -> bool:
    """¿Nombra una página o programa conocido (no YouTube Music)? Así "colócame Instagram" no va a la música."""
    said = words(text)
    if re.search(r"\b(?:youtube music|yt music)\b", said):
        return False
    names = [a for site in load_sites() if site.get("nombre") != "Google" for a in site["dice"]]
    names += [a for app in APPS for a in app["dice"]]
    return any(re.search(rf"\b{re.escape(words(n))}\b", said) for n in names)


# ---------------------------------------------------------------- programas

APPS = [
    {"nombre": "CapCut", "dice": ["capcut", "cap cut", "catcut", "cat cut", "kapcut", "kap cut"],
     "atajo": ["capcut"], "web": "https://www.capcut.com/"},
    {"nombre": "Adobe Acrobat", "dice": ["adobe acrobat", "acrobat", "acrobat reader"],
     "atajo": ["acrobat"], "web": "https://acrobat.adobe.com/"},
    {"nombre": "Illustrator", "dice": ["illustrator", "ilustrator", "ilustrador", "adobe ilustrador"],
     "atajo": ["illustrator"]},
    {"nombre": "Photoshop", "dice": ["photoshop", "photo shop", "fotoshop", "foto shop"],
     "atajo": ["photoshop"]},
    {"nombre": "InDesign", "dice": ["indesign", "in design", "indesing", "in desing"],
     "atajo": ["indesign"]},
    {"nombre": "Premiere Pro", "dice": ["premiere pro", "premiere", "premier pro", "premier"],
     "atajo": ["premiere"]},
    {"nombre": "Claude", "dice": ["claude", "claud", "clod", "cloud", "clode"],
     "atajo": ["claude"], "web": "https://claude.ai/new", "no_atajo": ["code"]},
    {"nombre": "Siki", "dice": ["siki", "ciki", "sikki", "seeki", "zikki"],
     "atajo": ["siki"]},
]


def _shortcut_dirs() -> list[Path]:
    env = os.environ
    dirs = [
        Path(env.get("APPDATA", "")) / "Microsoft/Windows/Start Menu/Programs",
        Path(env.get("PROGRAMDATA", "C:/ProgramData")) / "Microsoft/Windows/Start Menu/Programs",
        Path.home() / "Desktop",
        Path.home() / "OneDrive" / "Desktop",
        Path(env.get("PUBLIC", "C:/Users/Public")) / "Desktop",
    ]
    return [d for d in dirs if str(d) and d.is_dir()]


def find_shortcut(keys: list[str], avoid: list[str] | None = None) -> Path | None:
    avoid = ["uninstall", "desinstalar", "uninst", *(avoid or [])]
    for folder in _shortcut_dirs():
        for path in folder.rglob("*.lnk"):
            name = words(path.stem)
            joined = name.replace(" ", "")
            if any(k in joined for k in keys) and not any(a in name for a in avoid):
                return path
    return None


_OPEN_ANY = re.compile(r"\b(?:abre|abreme|abrir|inicia|ejecuta|lanza)\s+(?:el programa\s+|la app\s+|la aplicacion\s+)?(.+)$")


def match_any_app(text: str) -> tuple[str, Path] | None:
    """"Abre Figma": cualquier programa con acceso directo en el menú Inicio o el escritorio."""
    m = _OPEN_ANY.search(words(text))
    if not m:
        return None
    keys = [w for w in m.group(1).split() if w not in _STOP]
    if not keys or len(keys) > 3:
        return None
    link = find_shortcut(["".join(keys)])
    return (link.stem, link) if link else None


def match_app(text: str) -> dict | None:
    said = words(text)
    if not _VERB.search(said):
        return None
    for app in APPS:
        if any(re.search(rf"\b{re.escape(a)}\b", said) for a in app["dice"]):
            return app
    return None


# ---------------------------------------------------------------- archivos

_FILE_WORDS = r"archivo|archivos|documento|documentos|pdf|pdfs|trabajo|presentacion|imagen|foto|word|excel|diseno"
_FILE_ASK = re.compile(rf"\b(?:{_VERBS})\b.*?\b({_FILE_WORDS})\b\s*(.*)$")
_EXT = {"pdf": {".pdf"}, "pdfs": {".pdf"}, "word": {".doc", ".docx"}, "excel": {".xls", ".xlsx"},
        "presentacion": {".ppt", ".pptx", ".pdf", ".key"},
        "imagen": {".png", ".jpg", ".jpeg", ".webp", ".gif", ".svg"},
        "foto": {".png", ".jpg", ".jpeg", ".webp", ".heic"},
        "diseno": {".psd", ".ai", ".indd", ".fig", ".svg", ".png", ".jpg", ".pdf"}}
_SKIP_DIRS = {"node_modules", "appdata", "jarvis-app", "venv", ".venv", "__pycache__", "$recycle.bin"}


def match_file(text: str) -> tuple[list[str], set[str] | None] | None:
    """(palabras del nombre, extensiones) si la frase pide buscar o abrir un archivo."""
    said = words(text)
    m = _FILE_ASK.search(said)
    if not m:
        return None
    kind, rest = m.group(1), m.group(2)
    rest = re.sub(r"\b(?:en|con)\s+(?:adobe\s+)?acrobat(?:\s+reader)?\b.*$", "", rest)
    rest = re.sub(r"\ben\s+(?:mi|el|los|mis)\s+(?:portatil|computador|computadora|pc|archivos|carpetas)\b.*$", "", rest)
    rest = re.sub(r"^(?:que se llama|llamado|llamada|de nombre|sobre|de|del)\s+", "", rest.strip())
    keys = [w for w in rest.split() if w not in _STOP and len(w) > 1]
    if not keys:
        return None
    return keys, _EXT.get(kind)


def _search_roots() -> list[Path]:
    home = Path.home()
    roots = [home / n for n in ("Desktop", "Documents", "Downloads", "Pictures", "Videos", "OneDrive",
                                "Escritorio", "Documentos", "Descargas", "Imágenes")]
    seen, out = set(), []
    for r in roots:
        try:
            key = r.resolve()
        except OSError:
            continue
        if r.is_dir() and key not in seen:
            seen.add(key)
            out.append(r)
    return out


def find_files(keys: list[str], exts: set[str] | None, limit: int = 5, budget_s: float = 6.0) -> list[Path]:
    start = time.monotonic()
    scored: list[tuple[int, float, Path]] = []
    for root in _search_roots():
        for folder, dirs, files in os.walk(root):
            dirs[:] = [d for d in dirs if not d.startswith(".") and d.lower() not in _SKIP_DIRS]
            for f in files:
                p = Path(folder) / f
                if exts and p.suffix.lower() not in exts:
                    continue
                name = words(p.stem)
                score = sum(1 for k in keys if k in name)
                if score:
                    try:
                        mtime = p.stat().st_mtime
                    except OSError:
                        continue
                    scored.append((score, mtime, p))
            if time.monotonic() - start > budget_s:
                break
        if time.monotonic() - start > budget_s:
            break
    need = max(1, (len(keys) + 1) // 2)
    scored = [s for s in scored if s[0] >= need]
    scored.sort(key=lambda s: (s[0], s[1]), reverse=True)
    return [p for _, _, p in scored[:limit]]


# ---------------------------------------------------------------- abrir

def open_path(path: Path) -> bool:
    try:
        if sys.platform.startswith("win"):
            os.startfile(str(path))  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            os.spawnlp(os.P_NOWAIT, "open", "open", str(path))
        else:
            os.spawnlp(os.P_NOWAIT, "xdg-open", "xdg-open", str(path))
        return True
    except OSError:
        return False
