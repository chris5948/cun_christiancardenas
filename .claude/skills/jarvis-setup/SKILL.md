---
name: "jarvis-setup"
description: "Úsala para instalar, configurar o depurar un clon nuevo de JARVIS: micrófono que no funciona, \"mis sistemas de lenguaje están caídos\", dudas de navegador, fallos de login, permisos de Accesibilidad. (Use when installing or debugging JARVIS.)"
---

# Configuración de JARVIS

Todo lo siguiente se aprendió en instalaciones y sesiones reales, no se adivinó. Contrasta cada afirmación con el código citado antes de repetirla al usuario: si algo deja de ser cierto, la cita permite descubrirlo.

## El micrófono solo funciona en Google Chrome
El frontend usa la API Web Speech `SpeechRecognition` / `webkitSpeechRecognition` (`frontend/src/voice.ts`). Firefox nunca la ha implementado: no hay flag, polyfill ni solución alterna. El soporte de Safari es demasiado inconsistente. Si alguien quiere usar Firefox (o cualquier navegador que no sea Chrome) para el micrófono, dile directamente que no va a funcionar. El `README.md` ya indica este requisito.

## El permiso de micrófono de Chrome es por origen, INCLUYENDO EL PUERTO
`http://localhost:5173` y `http://localhost:5174` son orígenes distintos para el permiso del micrófono. Mover el frontend a otro puerto (reinicio de Vite tras un conflicto, marcador viejo, `--port` en el backend) pierde el permiso en silencio, y Chrome no vuelve a preguntar una vez descartado. Si el micrófono deja de funcionar cuando todo lo demás parece bien, primero pregunta si cambió el puerto de la URL y revisa `chrome://settings/content/microphone` para el origen exacto en uso.

## JARVIS funciona con la suscripción de Claude Code, nunca con una API key
El cerebro de voz (`brain.py`) es un único proceso `claude -p` de larga duración autenticado con el login de `claude` del usuario. `claude_env.child_env()` elimina todas las variables `ANTHROPIC_*` (y `CLAUDE_CODE_*`, `CLAUDECODE`) del entorno de cada proceso hijo, porque el CLI prefiere en silencio un `ANTHROPIC_API_KEY` heredado sobre la sesión iniciada (`claude auth status` sigue diciendo `loggedIn: true` mientras el cobro pasa a la clave).
- `ANTHROPIC_API_KEY` en `.env` no es un paso de instalación y no sirve de nada; señálalo si lo ves.
- La instalación es exactamente: instalar Claude Code (`npm install -g @anthropic-ai/claude-code`, versión 2.1.224 o superior) y ejecutar `claude` una vez para iniciar sesión con una suscripción de Claude. Ninguna clave en ningún lado.

## Un login vencido suena a problema de JARVIS, no de autenticación
Cuando la sesión OAuth del CLI no se puede renovar, el cerebro de voz falla y dice solo **"mis sistemas de lenguaje están caídos"**. El error real (`OAuth session expired and could not be refreshed`) está en el log del servidor. Si una instalación nueva "no habla", revisa primero el log.

Comprueba que `claude` tenga sesión iniciada **en el directorio de configuración que usará el proceso de JARVIS**. `CLAUDE_CONFIG_DIR` puede diferir del `~/.claude` por defecto (un falso negativo real: una sesión de depuración heredó `~/.claude-orcha` con login válido mientras el servidor lanzado desde Terminal usaba el directorio por defecto, sin login). Confirma el directorio (`echo $CLAUDE_CONFIG_DIR`, por defecto `~/.claude`) y ejecuta `claude auth status` con ese entorno exacto. La comprobación `claude_login` de `preflight.py` hace esto y nombra el directorio: lee su salida en vez de re-deducirlo.

## El permiso de Accesibilidad se concede a la app que LANZA a JARVIS
`dialog.py` envía una pulsación de tecla a la ventana de Terminal de una sesión de Claude Code mediante System Events, lo que requiere el permiso de Accesibilidad de macOS. macOS lo atribuye a la app que lanzó el proceso `python` (normalmente Terminal.app), no a `python` ni a `osascript`. Concede el permiso a Terminal.app (o a la app que inició el servidor) en Ajustes del Sistema → Privacidad y seguridad → Accesibilidad. Si ya está marcada y aun así falla, revisa si se ejecuta desde una ruta aleatoria `/private/var/.../AppTranslocation/` (`ps -o comm= -p <pid>`): el permiso no la sigue allí; muévela a `/Applications` y ábrela de nuevo. La comprobación `accessibility` de `preflight.py` detecta el fallo (error de AppleScript `-1728` / "not allowed assistive access") sin disparar el aviso de permiso.

## `FISH_API_KEY` es realmente obligatoria: no hay voz de respaldo
`tts.py` llama directamente a la API de Fish Audio; con la clave ausente o vacía, `synthesize_chunk` devuelve `None`: sin error y sin TTS local. Sin una clave real de fish.audio, JARVIS no tiene voz alguna, lo que parece "simplemente está dañado". No se puede omitir.

## Conectar un servicio: un solo archivo
JARVIS viene conectado a nada. Se conecta mediante MCP a través de un único archivo:

```
<JARVIS_DATA_DIR>/jarvis/connections.json     # por defecto: ./data/jarvis/connections.json
```

No el repositorio, no `~/.claude.json`, no `.mcp.json`. Se genera en el primer arranque con `data_paths.sync_connections()` con un bloque `mcpServers` vacío. Una entrada se ve como el bloque del README de cualquier servidor MCP:

```json
{
  "mcpServers": {
    "notion": {
      "command": "npx",
      "args": ["-y", "@notionhq/notion-mcp-server"],
      "env": { "NOTION_TOKEN": "secret_..." }
    }
  }
}
```

Un servidor por URL es `{"type": "http", "url": "https://..."}`. Luego **reinicia `server.py`**: la configuración se genera al arrancar (`server._write_mcp_config`) y nunca se vuelve a leer. Confírmalo preguntándole: "¿a qué estás conectado?" (ejecuta la herramienta `connections`, que informa de los servidores en marcha, las herramientas que ofrecen y lo que no pudo arrancar).

### Los otros servidores MCP del usuario son invisibles a propósito
`brain.py` pasa `--strict-mcp-config`, así que los servidores de `~/.claude.json`, del `.mcp.json` de un proyecto y los conectores de Claude Desktop se ignoran a propósito. Si "funciona en Claude Code" pero no en JARVIS, también debe estar en `connections.json`.

### Cuando no pasa nada (en orden de probabilidad; `connections` lo dice en voz alta y `_write_mcp_config` lo registra al arrancar)
- El archivo no se puede interpretar (p. ej. coma sobrante): todo se descarta.
- Falta el envoltorio `mcpServers` (se pegó la mitad interna del fragmento de un README).
- El servidor no arrancó: comando equivocado, falta `npx`, token rechazado (`"status": "failed"` en el evento init del CLI).
- El nombre: las herramientas llegan como `mcp__<servidor>__<herramienta>`, así que se rechaza un nombre con espacio, barra o `__`; también `jarvis`.
- No se reinició.

### Cada herramienta cuesta contexto en cada turno
Unos 250 tokens por herramienta, residentes en cada turno (doce herramientas ≈ 3.300; las treinta y una propias de JARVIS ≈ 7.600). Consejo: conecta lo que vayas a usar.

### Todo lo que devuelva un servidor conectado se trata como no confiable
Como una página web: `brain.untrusted_tool_source` marca el turno y `server._untrusted_content_refusal` cierra las herramientas que actúan durante el resto del turno. `server.TAINTING_TOOLS` nombra cada lector que marca un turno (archivos de repositorios, transcripciones de otras sesiones, salida de ejecuciones, documentos, la pantalla del usuario); todo lo que actúa queda cerrado, salvo `answer_dialog` y las herramientas que solo traen más para leer. Si JARVIS se niega a iniciar una ejecución justo después de leer un ticket de Jira o un README, es esto funcionando; pedirlo de nuevo lo reabre.

## Si algo de aquí está mal
Cada afirmación cita el archivo que la hace verdadera. Si el código citado cambió y la afirmación ya no se sostiene, dilo en vez de repetirla.