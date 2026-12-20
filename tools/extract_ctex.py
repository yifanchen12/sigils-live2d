import json, os, sys, io, struct
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
# 用法: python extract_ctex.py [SigilsAndOaths.pck] [pck_index.json] [输出目录]
PCK = sys.argv[1] if len(sys.argv) > 1 else os.environ.get('SIGILS_PCK', 'SigilsAndOaths.pck')
BASE = 112
OUT = sys.argv[3] if len(sys.argv) > 3 else os.environ.get('SIGILS_EXTRACT') or os.path.join(ROOT, 'extract')
IDX = sys.argv[2] if len(sys.argv) > 2 else os.path.join(HERE, 'pck_index.json')

idx = json.load(open(IDX, encoding='utf-8'))
data = open(PCK, 'rb').read()
os.makedirs(OUT, exist_ok=True)

meta = []
for e in idx['entries']:
    p = e['path']
    if not p.endswith('.ctex'):
        continue
    name = p.split('/')[-1].rsplit('.ctex', 1)[0]
    base = name.rsplit('-', 1)[0]  # strip hash
    o = BASE + e['off']
    blob = data[o:o + e['size']]
    if blob[:4] != b'GST2':
        continue
    ri = blob.find(b'RIFF')
    if ri < 0:
        meta.append({'base': base, 'name': name, 'size': e['size'], 'kind': 'unknown'})
        continue
    chunk = blob[ri:]
    riff_len = struct.unpack_from('<I', chunk, 4)[0]
    webp = chunk[:riff_len + 8]
    try:
        im = Image.open(io.BytesIO(webp))
        im.load()
    except Exception as ex:
        meta.append({'base': base, 'name': name, 'size': e['size'], 'kind': 'webp-fail:%s' % ex})
        continue
    outp = os.path.join(OUT, base + '.png')
    if os.path.exists(outp):
        outp = os.path.join(OUT, base + '_' + name[-8:] + '.png')
    im.save(outp)
    meta.append({'base': base, 'file': os.path.basename(outp), 'w': im.width, 'h': im.height,
                 'mode': im.mode, 'bytes': os.path.getsize(outp), 'pck_size': e['size']})

json.dump(meta, open(os.path.join(OUT, 'meta.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=0)
casts = [m for m in meta if m['base'].startswith('cast-')]
print('extracted', len([m for m in meta if 'file' in m]), '/', len(meta))
print('cast files:', len(casts))
for m in casts:
    print(m['file'], m.get('w'), m.get('h'), m.get('mode'))
