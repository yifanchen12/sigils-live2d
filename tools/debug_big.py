# -*- coding: utf-8 -*-
"""把指定 id 的锚点叠加大图导出来看：颈(红) 胯(蓝) 头椭圆(青) 颈->胯(金)。"""
import json, os, sys
from PIL import Image, ImageDraw

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
M = os.path.join(BASE, 'models')
db = json.load(open(os.path.join(M, 'index.json'), encoding='utf-8'))
by = {m['id']: m for m in db['models']}

ids = sys.argv[1:] or ['0', '3', '7', '13', '20', '33']
ids = ['c%02d' % int(i) for i in ids]
CELL = 264
COLS = min(7, len(ids))
ROWS = (len(ids) + COLS - 1) // COLS
sheet = Image.new('RGBA', (COLS * CELL, ROWS * CELL), (18, 19, 24, 255))
d = ImageDraw.Draw(sheet)
for i, cid in enumerate(ids):
    r = by[cid]
    im = Image.open(os.path.join(M, r['file'])).convert('RGBA')
    s = CELL / max(r['w'], r['h'])
    im = im.resize((max(1, round(r['w'] * s)), max(1, round(r['h'] * s))), Image.LANCZOS)
    gx = (i % COLS) * CELL + (CELL - im.width) // 2
    gy = (i // COLS) * CELL + (CELL - im.height) // 2
    sheet.alpha_composite(im, (gx, gy))
    P = lambda p: (p[0] * s + gx, p[1] * s + gy)
    nx, ny = P(r['neck'])
    hx, hy = P(r['hip'])
    cx, cy = P(r['headC'])
    rx, ry = r['headR'][0] * s, r['headR'][1] * s
    d.line([nx, ny, hx, hy], fill=(255, 210, 90, 200), width=2)
    d.ellipse([cx - rx, cy - ry, cx + rx, cy + ry], outline=(90, 235, 235, 235), width=2)
    d.ellipse([nx - 4, ny - 4, nx + 4, ny + 4], fill=(255, 70, 70, 255))
    d.ellipse([hx - 4, hy - 4, hx + 4, hy + 4], fill=(80, 165, 255, 255))
    d.text(((i % COLS) * CELL + 6, (i // COLS) * CELL + 6),
           cid + (' f' if r['anchor'] != 'skin' else ''), fill=(200, 205, 215, 255))
out = os.path.join(BASE, 'docs', 'debug_anchors_big.png')
sheet.save(out)
print(out, sheet.size)
