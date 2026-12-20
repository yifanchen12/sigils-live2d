# -*- coding: utf-8 -*-
"""把 Godot 4 .pck 里所有文件原样导出（保留 res:// 路径结构）。

用法:
    python pck_dump.py SigilsAndOaths.pck pck_index.json out_dir
"""
import os, sys, json, hashlib

HERE = os.path.dirname(os.path.abspath(__file__))
PCK = sys.argv[1] if len(sys.argv) > 1 else sys.exit('usage: pck_dump.py <pck> [index.json] [outdir]')
IDX = sys.argv[2] if len(sys.argv) > 2 else os.path.join(HERE, 'pck_index.json')
OUT = sys.argv[3] if len(sys.argv) > 3 else os.path.join(os.path.dirname(HERE), 'pck_raw')
BASE = 112  # 该导出包的 file_base（pck_index.json 里的 off 都以此为零点）

data = open(PCK, 'rb').read()
ents = json.load(open(IDX, encoding='utf-8'))['entries']

os.makedirs(OUT, exist_ok=True)
manifest = []
for e in ents:
    off, size = BASE + e['off'], e['size']
    blob = data[off:off + size]
    dst = os.path.join(OUT, e['path'].lstrip('/').replace(':', '_'))
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    open(dst, 'wb').write(blob)
    manifest.append({'path': e['path'], 'size': size, 'sha': hashlib.sha256(blob).hexdigest()[:16]})

json.dump(manifest, open(os.path.join(OUT, '_manifest.json'), 'w', encoding='utf-8'),
          ensure_ascii=False, indent=0)
print('dumped', len(manifest), 'files ->', OUT)
