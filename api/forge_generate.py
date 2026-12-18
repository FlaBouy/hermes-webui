"""FORGE phase 5 (Rick 2026-12-17): an AI starting shape from a picture, generated on this Mac only.
The picture and the generated STL are saved in the project's forge/generated folder; the STL is also added to the
project's starting files as "AI shape N.stl" so it imports like any other file. The shape has no true size."""
import json, os, subprocess, threading
from pathlib import Path

HOME = Path(os.getenv('FORGE_AI_HOME', str(Path.home() / '.local/share/vulcan-forge/ai')))
PY, SCRIPT = HOME / 'venv-hy/bin/python', HOME / 'forge_gen.py'
RUN = threading.Lock()
IMG_MAX = 15_000_000


def ready():
    return PY.is_file() and SCRIPT.is_file() and (HOME / 'hf').is_dir()


def handle(bp, mesh, handler, q, method, respond):
    name = q['name'][0]
    if method == 'GET':
        if not ready():
            return respond(handler, {'error': 'The local shape generator is not installed.'}, status=503)
        return respond(handler, {'ready': True, 'busy': RUN.locked(), 'model': 'Hunyuan3D-2 mini, local'})
    size = int(handler.headers.get('Content-Length', '0'))
    ct = handler.headers.get_content_type()
    if ct not in ('image/png', 'image/jpeg') or not 100 <= size <= IMG_MAX:
        raise ValueError('Send a PNG or JPEG picture under 15 MB.')
    data = handler.rfile.read(size)
    if not RUN.acquire(blocking=False):
        return respond(handler, {'error': 'A shape is already being generated. Wait for it to finish.'}, status=409)
    try:
        with bp.LOCK:
            if not bp.project(name).is_dir():
                raise ValueError('Save the project first.')
            g = mesh.forge_dir(bp, name, make=True) / 'generated'
            g.mkdir(exist_ok=True)
            k = 1 + max([int(p.stem[4:8]) for p in g.glob('gen-[0-9][0-9][0-9][0-9].*')] + [0])
            img = g / f'gen-{k:04d}.{"png" if ct == "image/png" else "jpg"}'
            with open(img, 'xb') as h:
                h.write(data)
        stl, meta = g / f'gen-{k:04d}.stl', g / f'gen-{k:04d}.json'
        env = {**os.environ, 'HF_HOME': str(HOME / 'hf'), 'HF_HUB_OFFLINE': '1', 'PYTORCH_ENABLE_MPS_FALLBACK': '1'}
        r = subprocess.run([str(PY), str(SCRIPT), str(img), str(stl), str(meta)], env=env, capture_output=True, text=True, timeout=900)
        if r.returncode or not stl.is_file():
            (g / f'gen-{k:04d}.log').write_text(r.stdout[-20000:] + r.stderr[-20000:])
            return respond(handler, {'error': f'The generator failed (log saved as generated/gen-{k:04d}.log).'}, status=502)
        info = json.loads(meta.read_text())
        added = bp.add_file(name, f'AI shape {k}.stl', stl.read_bytes())
        return respond(handler, {**info, 'n': k, 'file': added['name']})
    finally:
        RUN.release()
