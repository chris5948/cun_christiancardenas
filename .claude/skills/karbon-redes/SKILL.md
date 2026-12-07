---
name: karbon-redes
description: "Producción y estrategia de redes de KARBON (antes GrafStyles), marca de ropa urbana DTF de Ibagué: editar reels/TikToks con ffmpeg (cortes, transiciones, texto, voz, música), generar carruseles e historias con la marca, calendario semanal de publicación, guiones, preventa antes de producir y envíos nacionales. Úsala cuando pidan contenido, edición de video, calendario, estrategia de ventas o envíos de KARBON."
---

# KARBON · Redes y ventas

Todo el contenido usa **material real** (videos y fotos grabados por el usuario, su voz, su cara). No se generan personas, voces ni imágenes con IA salvo que el usuario lo pida explícitamente.

## Marca (resumen del manual `karbon/karbon-manual.html`)
- Colores: Carbón `#0B0B0B`, Cal `#FFFFFF`, Noche `#142875`, Brasa `#FF6B35` (solo acentos y precios).
- Tipos: Oswald (titulares, mayúsculas), Archivo (texto), IBM Plex Mono (datos).
- Tono: directo, de calle, local. Precio visible siempre. Nada de "descubre nuestra exclusiva colección".
- Nunca Brasa sobre Noche en texto pequeño, ni texto Brasa sobre Cal.

## Herramientas (en `scripts/`)
1. **`slides.js`**: carruseles (1080×1350), historias y overlays de texto transparentes (1080×1920). Texto entre `*asteriscos*` sale en Brasa. `node scripts/slides.js spec.json salida/`
2. **`reel.py`**: edita el reel con ffmpeg a partir de un `edit.json` (formato en el encabezado del script): recorta, ajusta a 9:16, transiciones `xfade`, cámara lenta, foto fija con zoom suave, overlay de texto, voz en off, música y audio normalizado a -14 LUFS. `python3 scripts/reel.py edit.json`

Requisitos: ffmpeg, Node con Playwright, Python 3. Corre igual en la nube o en el computador del usuario.

### En el portátil Windows de Christian (lanzado por JARVIS)
- Carpeta de material: `%USERPROFILE%\Documents\KARBON\Material` (clips, fotos, voz). Entregas en `%USERPROFILE%\Documents\KARBON\Entregas\<fecha>_<tema>\`.
- Python se llama `python` o `py -3` (no `python3`): `python .claude\skills\karbon-redes\scripts\reel.py edit.json`.
- Si falta ffmpeg: `winget install -e --id Gyan.FFmpeg` (pedir permiso; luego abrir una terminal nueva).
- Si falta Playwright para `slides.js`: en la raíz del repositorio `npm install playwright` y `npx playwright install chromium` (pedir permiso).
- Rutas con espacios entre comillas. Al terminar, abrir la carpeta de entrega con `explorer`.
- La ficha de marca actualizada está en `jarvis/karbon.md`.

## Cómo editar un reel profesional (reglas)
- **Gancho en 0–2 s**: texto grande en pantalla + la imagen más fuerte primero. Nada de logo al inicio.
- **Cortes cada 1–2,5 s**, al ritmo del beat. Duración total 12–25 s.
- Transición `fade` o `slideleft` de 0,2–0,3 s; una sola familia por video.
- Texto en el tercio central (evitar los 250 px de arriba y 400 px de abajo que tapa la interfaz).
- Cierre: producto + precio + "pide por DM". El tag de KARBON solo al final.
- Música: solo con licencia (biblioteca de Instagram/TikTok al publicar, o libre de derechos). Si se agrega en la app, exportar sin música.

## Flujo de trabajo
1. Pedir al usuario los clips (celular vertical, 4K/30 fps si puede) y, si aplica, su voz grabada.
2. Revisar con `ffprobe` duración y orientación; elegir los mejores momentos.
3. Escribir el `edit.json` y los overlays con `slides.js`; renderizar; extraer 3 fotogramas para revisar.
4. Entregar el `.mp4` + caption + hashtags + hora sugerida de publicación.

## Estrategia: ver `referencias/estrategia.md`
Calendario semanal, guiones, preventa antes de producir, métricas y envíos fuera de Ibagué.
