// Renderiza slides de marca KARBON a PNG (carrusel 1080x1350, historia/overlay 1080x1920).
// Uso: node slides.js spec.json carpeta_salida
// spec: {"size":"carrusel"|"historia"|"overlay", "slides":[{"bg":"carbon|cal|noche|brasa|transparente",
//        "kicker":"1/6", "title":"TEXTO", "body":"texto", "price":"$89.000", "img":"ruta.jpg"}]}
const {chromium} = require('playwright');
const fs = require('fs'), path = require('path');
const C = {carbon:'#0B0B0B', cal:'#FFFFFF', noche:'#142875', brasa:'#FF6B35', transparente:'transparent'};
const INK = {carbon:'#FFFFFF', noche:'#FFFFFF', cal:'#0B0B0B', brasa:'#0B0B0B', transparente:'#FFFFFF'};
const SIZES = {carrusel:[1080,1350], historia:[1080,1920], overlay:[1080,1920]};
const esc = s => String(s ?? '').replace(/[&<>]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;'}[c]));

(async () => {
  const [specPath, out] = process.argv.slice(2);
  const spec = JSON.parse(fs.readFileSync(specPath, 'utf8'));
  const [W, H] = SIZES[spec.size || 'carrusel'];
  fs.mkdirSync(out, {recursive: true});
  const b = await chromium.launch();
  const p = await b.newPage({viewport: {width: W, height: H}});
  for (const [i, s] of spec.slides.entries()) {
    const bg = s.bg || 'carbon', ink = INK[bg] || '#fff';
    const img = s.img ? `<img src="data:image/jpeg;base64,${fs.readFileSync(s.img).toString('base64')}" style="position:absolute;inset:0;width:100%;height:100%;object-fit:cover">` : '';
    const shade = s.img ? '<div style="position:absolute;inset:0;background:linear-gradient(transparent 40%,rgba(0,0,0,.75))"></div>' : '';
    const overlay = spec.size === 'overlay';
    const html = `<html><head><link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Oswald:wght@600;700&family=Archivo:wght@500&family=IBM+Plex+Mono&display=swap">
<style>body{margin:0;width:${W}px;height:${H}px;background:${C[bg]};color:${ink};position:relative;overflow:hidden;font-family:Archivo,sans-serif}
.box{position:absolute;left:80px;right:80px;${overlay ? 'top:220px' : 'bottom:110px'};display:flex;flex-direction:column;gap:28px}
.k{font:28px 'IBM Plex Mono',monospace;letter-spacing:3px;text-transform:uppercase;opacity:.8}
.t{font:700 ${s.titleSize || 110}px/0.95 Oswald,sans-serif;text-transform:uppercase;${overlay ? 'text-shadow:0 4px 18px rgba(0,0,0,.6)' : ''}}
.t em{font-style:normal;color:${bg === 'brasa' ? '#0B0B0B' : '#FF6B35'}}
.b{font-size:40px;line-height:1.35;max-width:880px}
.p{align-self:flex-start;background:#FF6B35;color:#0B0B0B;font:700 64px Oswald,sans-serif;padding:8px 26px}
.f{position:absolute;left:80px;right:80px;top:70px;display:flex;justify-content:space-between;font:26px 'IBM Plex Mono',monospace;letter-spacing:3px;opacity:${overlay ? 0 : .8}}</style></head>
<body>${img}${shade}<div class="f"><span>KARBON</span><span>${esc(spec.handle || '@karbon')}</span></div>
<div class="box">${s.kicker ? `<div class="k">${esc(s.kicker)}</div>` : ''}${s.title ? `<div class="t">${esc(s.title).replace(/\*(.+?)\*/g, '<em>$1</em>')}</div>` : ''}${s.body ? `<div class="b">${esc(s.body)}</div>` : ''}${s.price ? `<div class="p">${esc(s.price)}</div>` : ''}</div></body></html>`;
    await p.setContent(html, {waitUntil: 'networkidle'});
    await p.evaluate(() => document.fonts.ready);
    const f = path.join(out, `slide_${String(i + 1).padStart(2, '0')}.png`);
    await p.screenshot({path: f, omitBackground: bg === 'transparente'});
    console.log(f);
  }
  await b.close();
})();
