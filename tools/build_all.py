# -*- coding: utf-8 -*-
"""把**全部** cast 立绘一次打进 pck：定锚点 → 烘焙 6 帧 → 帧贴图 → AnimatedTexture → 重打。

与 make_mod.py 的区别：
  * 目标是 `assets/art/characters/v3/full/*.png`（游戏里真正画出来的全尺寸立绘，84 张）
  * 锚点由 rig_auto.py 从立绘自身自动检测（make_mod 需要事先有 rig.json）
  * 只重打一次包；数百个替换/新增通过 `pck_pack.py --job` 清单文件传递
  * 默认用有损 WebP（84×6 帧无损会撑爆包体）

用法:
    python tools/build_all.py --src 原版.pck --index pck_index.json --dump pck_raw \\
        --portraits extract --work mod/all --out mod/SigilsAndOaths.pck \\
        --frames 6 --loop 2.4 --lossy 88

    --only warden,archer    只做前几个（先验锚点）
    --limit 4               同上，按名字排序取前 N 个
    --no-pack               只产出中间件，不重打 pck
"""
import argparse
import glob
import json
import os
import re
import struct
import subprocess
import sys

from PIL import Image, ImageDraw

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)

from rig_auto import anchors_for           # noqa: E402
from bake_anim import bake                 # noqa: E402
from make_mod import wrap_ctex, write_tres  # noqa: E402

TARGET_DIR = 'assets/art/characters/v3/full'
PREFIX, OFF_SIZE = 56, 52


def ctex_head(tpl_bytes):
    w, h = struct.unpack_from('<II', tpl_bytes, 8)
    return w, h


def load_targets(dump):
    out = []
    for imp in sorted(glob.glob(os.path.join(dump, TARGET_DIR, '*.png.import'))):
        name = os.path.basename(imp)[:-len('.png.import')]
        s = open(imp, encoding='utf-8').read()
        uid = re.search(r'uid="(uid://[^"]+)"', s)
        path = re.search(r'path="res://([^"]+)"', s)
        if not path:
            continue
        out.append({'name': name, 'import': '%s/%s.png.import' % (TARGET_DIR, name),
                    'uid': uid.group(1) if uid else '', 'ctex': path.group(1)})
    return out


def find_png(portraits, name):
    for cand in ('%s.png.png' % name, '%s.png' % name):
        p = os.path.join(portraits, cand)
        if os.path.exists(p):
            return p
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--src', required=True)
    ap.add_argument('--index', required=True)
    ap.add_argument('--dump', required=True)
    ap.add_argument('--portraits', required=True, help='978 张已解码 PNG 的目录（extract_ctex.py 产出）')
    ap.add_argument('--work', required=True)
    ap.add_argument('--out', required=True)
    ap.add_argument('--frames', type=int, default=6)
    ap.add_argument('--loop', type=float, default=2.4)
    ap.add_argument('--lossy', type=int, default=88, help='0 = 无损（很慢很大）')
    ap.add_argument('--fps', type=float, default=10.0, help='写进 .tres 的 speed（实测对成品无效，仅存档）')
    ap.add_argument('--only', default='', help='逗号分隔的角色名，只做这些')
    ap.add_argument('--limit', type=int, default=0)
    ap.add_argument('--no-pack', action='store_true')
    a = ap.parse_args()

    for sub in ('rig', 'frames', 'ctex', 'tres', 'imp'):
        os.makedirs(os.path.join(a.work, sub), exist_ok=True)

    targets = load_targets(a.dump)
    if a.only:
        keep = {s.strip() for s in a.only.split(',') if s.strip()}
        targets = [t for t in targets if t['name'] in keep]
    if a.limit:
        targets = targets[:a.limit]
    print('目标 %d 张 · %d 帧/张 · lossy %s' % (len(targets), a.frames, a.lossy or 'off'))

    replace, add, manifest, skipped = {}, [], [], []
    for n, t in enumerate(targets, 1):
        name = t['name']
        png = find_png(a.portraits, name)
        tpl_path = os.path.join(a.dump, t['ctex'])
        if not png or not os.path.exists(tpl_path):
            skipped.append((name, '缺 %s' % ('PNG' if not png else 'ctex')))
            continue
        tpl = open(tpl_path, 'rb').read()
        tw, th = ctex_head(tpl)
        im = Image.open(png)
        if im.size != (tw, th):
            skipped.append((name, '尺寸 %dx%d != ctex %dx%d' % (im.width, im.height, tw, th)))
            continue

        rig_p = os.path.join(a.work, 'rig', name + '.json')
        if os.path.exists(rig_p):
            rig = json.load(open(rig_p, encoding='utf-8'))
        else:
            rig = anchors_for(png)
            json.dump(rig, open(rig_p, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)

        fdir = os.path.join(a.work, 'frames', name)
        have = sorted(glob.glob(os.path.join(fdir, 'f*.png')))
        if len(have) != a.frames:
            bake(Image.open(png).convert('RGBA'), rig, a.frames, a.loop, fdir)

        res_paths = []
        for i in range(a.frames):
            rel = 'anim/%s_%03d.ctex' % (name, i)
            local = os.path.join(a.work, 'ctex', '%s_%03d.ctex' % (name, i))
            if not (os.path.exists(local) and os.path.getsize(local) > PREFIX + 64):
                open(local, 'wb').write(wrap_ctex(os.path.join(fdir, 'f%03d.png' % i), tpl, a.lossy))
            add.append([rel, local])
            res_paths.append('res://' + rel)

        tres_local = os.path.join(a.work, 'tres', name + '_live.tres')
        tres_res = 'res://anim/%s_live.tres' % name
        write_tres(tres_local, res_paths, a.fps)
        add.append([tres_res, tres_local])

        imp_src = os.path.join(a.dump, t['import'])
        s = open(imp_src, encoding='utf-8').read()
        old = [ln for ln in s.splitlines() if ln.startswith('path=')][0]
        s = s.replace(old, 'path="%s"' % tres_res).replace('type="CompressedTexture2D"', 'type="Texture2D"')
        imp_local = os.path.join(a.work, 'imp', name + '.png.import')
        open(imp_local, 'w', encoding='utf-8', newline='\n').write(s)
        replace['res://' + t['import']] = imp_local

        manifest.append({'name': name, 'uid': t['uid'], 'size': [im.width, im.height],
                         'frames': a.frames, 'tres': tres_res, 'anchor': rig['anchor'],
                         'headC': rig['headC'], 'headR': rig['headR'],
                         'neck': rig['neck'], 'hip': rig['hip']})
        print('  [%2d/%2d] %-20s %dx%d  anchor=%-9s fps=%s' %
              (n, len(targets), name, im.width, im.height, rig['anchor'], a.fps))

    json.dump({'count': len(manifest), 'frames': a.frames, 'lossy': a.lossy,
               'characters': manifest, 'skipped': skipped},
              open(os.path.join(a.work, 'manifest.json'), 'w', encoding='utf-8'),
              ensure_ascii=False, indent=1)
    if skipped:
        print('跳过 %d 张：%s' % (len(skipped), skipped[:5]))

    # 锚点检视图：每格 136px，青=头椭圆 红=颈 蓝=胯
    cols, cell = 7, 136
    rows = (len(manifest) + cols - 1) // cols
    sheet = Image.new('RGBA', (cols * cell, max(1, rows) * cell), (18, 19, 24, 255))
    d = ImageDraw.Draw(sheet)
    for i, m in enumerate(manifest):
        png = find_png(a.portraits, m['name'])
        im = Image.open(png).convert('RGBA')
        s2 = min(cell / im.width, cell / im.height)
        im = im.resize((max(1, int(im.width * s2)), max(1, int(im.height * s2))), Image.LANCZOS)
        gx, gy = (i % cols) * cell, (i // cols) * cell
        sheet.alpha_composite(im, (gx + (cell - im.width) // 2, gy + (cell - im.height) // 2))
        ox, oy = gx + (cell - im.width) // 2, gy + (cell - im.height) // 2
        hx, hy = ox + m['headC'][0] * s2, oy + m['headC'][1] * s2
        rx, ry = m['headR'][0] * s2, m['headR'][1] * s2
        d.ellipse([hx - rx, hy - ry, hx + rx, hy + ry], outline=(80, 220, 220, 230))
        nx, ny = ox + m['neck'][0] * s2, oy + m['neck'][1] * s2
        px2, py2 = ox + m['hip'][0] * s2, oy + m['hip'][1] * s2
        d.ellipse([nx - 2, ny - 2, nx + 2, ny + 2], fill=(255, 70, 70, 255))
        d.ellipse([px2 - 2, py2 - 2, px2 + 2, py2 + 2], fill=(70, 160, 255, 255))
    sheet.save(os.path.join(a.work, 'anchors_sheet.png'))
    print('锚点检视图 ->', os.path.join(a.work, 'anchors_sheet.png'))

    if a.no_pack:
        print('--no-pack：不重打')
        return

    job = {'replace': replace, 'add': add}
    job_p = os.path.join(a.work, 'pack_job.json')
    json.dump(job, open(job_p, 'w', encoding='utf-8'), ensure_ascii=False)
    print('repack: %d 替换 / %d 新增 -> %s' % (len(replace), len(add), a.out))
    cmd = [sys.executable, os.path.join(HERE, 'pck_pack.py'), '--src', a.src, '--index', a.index,
           '--data', a.dump, '--out', a.out, '--job', job_p]
    r = subprocess.run(cmd, check=False)
    sys.exit(r.returncode)


if __name__ == '__main__':
    main()
