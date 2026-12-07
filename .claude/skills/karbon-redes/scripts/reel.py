#!/usr/bin/env python3
"""Edita un reel/TikTok vertical (1080x1920, 30 fps) solo con ffmpeg: cortes, transiciones,
overlays de texto PNG (de slides.js), voz en off, música y volumen normalizado (-14 LUFS).

Uso: python3 reel.py edit.json
edit.json:
{
  "out": "reel.mp4",
  "transition": "fade",        # fade | slideleft | wipeleft | circleopen | none  (xfade de ffmpeg)
  "tdur": 0.3,                 # duración de la transición en segundos
  "clips": [
    {"file": "muro.mp4", "start": 2.0, "end": 4.5, "overlay": "txt/slide_01.png"},
    {"file": "foto.jpg", "dur": 2.0},                      # imagen fija (con zoom suave)
    {"file": "prensa.mp4", "start": 0, "end": 3, "speed": 0.5, "mute": true}
  ],
  "voice": "voz.m4a", "voice_vol": 1.0,      # opcional: tu voz grabada
  "music": "beat.mp3", "music_vol": 0.18,    # opcional: música con licencia
  "keep_clip_audio": true                    # sonido original de los clips
}
"""
import json, os, subprocess, sys, tempfile

W, H, FPS = 1080, 1920, 30
IMG = ('.jpg', '.jpeg', '.png', '.webp')


def run(cmd):
    r = subprocess.run(cmd[:1] + ['-nostdin'] + cmd[1:], capture_output=True, text=True, stdin=subprocess.DEVNULL)
    if r.returncode:
        sys.exit('ffmpeg falló:\n' + ' '.join(cmd) + '\n' + r.stderr[-2000:])


def dur(f):
    return float(subprocess.check_output(['ffprobe', '-v', 'error', '-show_entries', 'format=duration',
                                          '-of', 'csv=p=0', f]).strip())


def has_audio(f):
    out = subprocess.check_output(['ffprobe', '-v', 'error', '-select_streams', 'a', '-show_entries',
                                   'stream=index', '-of', 'csv=p=0', f]).strip()
    return bool(out)


def segment(c, i, tmp, keep_audio):
    """Normaliza un clip a 1080x1920/30fps con audio estéreo 48k (silencio si no tiene)."""
    out = os.path.join(tmp, f'seg{i:02d}.mp4')
    fit = f'scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},setsar=1,fps={FPS}'
    speed = float(c.get('speed', 1))
    if c['file'].lower().endswith(IMG):
        d = float(c.get('dur', 2))
        frames = int(d * FPS)
        vin = ['-i', c['file']]  # un solo fotograma; zoompan genera la duración
        vf = (f'scale={W*2}:{H*2}:force_original_aspect_ratio=increase,crop={W*2}:{H*2},'
              f"zoompan=z='min(zoom+0.0008,1.08)':d={frames}:s={W}x{H}:fps={FPS},setsar=1")
        audio_ok = False
        tlen = d
    else:
        s, e = float(c.get('start', 0)), c.get('end')
        vin = ['-ss', str(s)] + (['-to', str(e)] if e is not None else []) + ['-i', c['file']]
        vf = fit + (f',setpts=PTS/{speed}' if speed != 1 else '')
        tlen = ((float(e) if e is not None else dur(c['file'])) - s) / speed
        audio_ok = keep_audio and not c.get('mute') and has_audio(c['file'])
    cmd = ['ffmpeg', '-y'] + vin
    inputs = 1
    if c.get('overlay'):
        cmd += ['-loop', '1', '-i', c['overlay']]
        inputs += 1
    if not audio_ok:
        cmd += ['-f', 'lavfi', '-i', 'anullsrc=r=48000:cl=stereo']
    fc = f'[0:v]{vf}[v0]'
    if c.get('overlay'):
        fc += f';[1:v]scale={W}:{H}[ov];[v0][ov]overlay=0:0:shortest=1[v]'
    else:
        fc += ';[v0]null[v]'
    if audio_ok:
        fc += ';[0:a]aresample=48000,aformat=channel_layouts=stereo' + (f',atempo={speed}' if speed != 1 and 0.5 <= speed <= 2 else '') + '[a]'
    else:
        fc += f';[{inputs}:a]anull[a]'
    cmd += ['-filter_complex', fc, '-map', '[v]', '-map', '[a]', '-t', f'{tlen:.3f}',
            '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '18', '-pix_fmt', 'yuv420p',
            '-c:a', 'aac', '-b:a', '192k', out]
    run(cmd)
    return out


def main():
    spec = json.load(open(sys.argv[1]))
    base = os.path.dirname(os.path.abspath(sys.argv[1]))
    os.chdir(base)
    tmp = tempfile.mkdtemp(prefix='reel_', dir=os.environ.get('REEL_TMP'))
    segs = [segment(c, i, tmp, spec.get('keep_clip_audio', True)) for i, c in enumerate(spec['clips'])]
    tr, td = spec.get('transition', 'fade'), float(spec.get('tdur', 0.3))
    if tr == 'none':
        td = 0.0
    cmd = ['ffmpeg', '-y']
    for s in segs:
        cmd += ['-i', s]
    fc, vlast, alast, offset = [], '[0:v]', '[0:a]', 0.0
    for i in range(1, len(segs)):
        offset += dur(segs[i - 1]) - td
        if td:
            fc.append(f'{vlast}[{i}:v]xfade=transition={tr}:duration={td}:offset={offset:.3f}[v{i}]')
            fc.append(f'{alast}[{i}:a]acrossfade=d={td}[a{i}]')
        else:
            fc.append(f'{vlast}[{i}:v]concat=n=2:v=1:a=0[v{i}]')
            fc.append(f'{alast}[{i}:a]concat=n=2:v=0:a=1[a{i}]')
        vlast, alast = f'[v{i}]', f'[a{i}]'
    n = len(segs)
    mix = [alast]
    if spec.get('voice'):
        cmd += ['-i', spec['voice']]
        fc.append(f'[{n}:a]volume={spec.get("voice_vol", 1.0)}[vo]')
        mix.append('[vo]')
        n += 1
    if spec.get('music'):
        cmd += ['-stream_loop', '-1', '-i', spec['music']]
        fc.append(f'[{n}:a]volume={spec.get("music_vol", 0.18)}[mu]')
        mix.append('[mu]')
    fc.append(f'{"".join(mix)}amix=inputs={len(mix)}:duration=first:normalize=0,loudnorm=I=-14:TP=-1.5:LRA=11[aout]')
    cmd += ['-filter_complex', ';'.join(fc), '-map', vlast if len(segs) > 1 else '0:v', '-map', '[aout]',
            '-c:v', 'libx264', '-preset', 'medium', '-crf', '18', '-pix_fmt', 'yuv420p', '-r', str(FPS),
            '-c:a', 'aac', '-b:a', '192k', '-ar', '48000', '-movflags', '+faststart', spec.get('out', 'reel.mp4')]
    run(cmd)
    print(f'Listo: {spec.get("out", "reel.mp4")} ({dur(spec.get("out", "reel.mp4")):.1f} s)')


if __name__ == '__main__':
    main()
