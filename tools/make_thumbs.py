# -*- coding: utf-8 -*-
"""生成缩略图 + 84 人总览联系图。"""
import json, os
from PIL import Image

OUT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
idx = json.load(open(os.path.join(OUT, 'models', 'index.json'), encoding='utf-8'))
models = idx['models']
os.makedirs(os.path.join(OUT, 'thumbs'), exist_ok=True)

for m in models:
    im = Image.open(os.path.join(OUT, 'models', m['file']))
    im.thumbnail((160, 160), Image.LANCZOS)
    bg = Image.new('RGBA', (160, 160), (0, 0, 0, 0))
    bg.alpha_composite(im, ((160 - im.width) // 2, (160 - im.height) // 2))
    bg.save(os.path.join(OUT, 'thumbs', m['id'] + '.png'), optimize=True)

# 总览图
cols = 12
cell = 170
rows = (len(models) + cols - 1) // cols
sheet = Image.new('RGBA', (cols * cell, rows * cell), (18, 19, 23, 255))
for i, m in enumerate(models):
    im = Image.open(os.path.join(OUT, 'models', m['file']))
    im.thumbnail((cell - 12, cell - 12), Image.LANCZOS)
    x = (i % cols) * cell + (cell - im.width) // 2
    y = (i // cols) * cell + (cell - im.height) // 2
    sheet.alpha_composite(im, (x, y))
sheet.convert('RGB').save(os.path.join(OUT, 'contact_sheet.png'), optimize=True)
print('thumbs', len(models), 'sheet', sheet.size)
