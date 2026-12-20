# -*- coding: utf-8 -*-
"""把烤好的帧序列塞进游戏：生成帧贴图 + AnimatedTexture + 改 .import + 重打 pck。

对每个目标立绘：
  1) 每帧 PNG -> .ctex（借用原贴图的 GST2 头，尺寸必须一致）
  2) 写一个 AnimatedTexture 文本资源 `.tres`，逐帧引用这些 .ctex
  3) 把 `<name>.png.import` 的 path 指向这个 .tres（uid 保留，仍指向原 png 路径）
  4) 整包重打，其它字节不动

作业文件（JSON）示例见 make_mod.json。

用法:
    python make_mod.py make_mod.json
"""
import os, sys, io, json, struct, subprocess
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
PREFIX = 56      # GST2 头 + 单 mipmap 描述，RIFF 从 56 开始
OFF_SIZE = 52


def wrap_ctex(png_path, tpl_bytes, lossy=0):
    """lossy>0 时有损 WebP（method 4，快）；0 为无损 method 6（慢但完全还原）。"""
    im = Image.open(png_path)
    if im.mode != 'RGBA':
        im = im.convert('RGBA')
    tw, th = struct.unpack_from('<II', tpl_bytes, 8)
    if (im.width, im.height) != (tw, th):
        sys.exit('尺寸不符: %s 是 %dx%d，模板 %dx%d' % (png_path, im.width, im.height, tw, th))
    buf = io.BytesIO()
    if lossy:
        im.save(buf, 'WEBP', quality=int(lossy), method=4)
    else:
        im.save(buf, 'WEBP', lossless=True, quality=100, method=6)
    webp = buf.getvalue()
    head = bytearray(tpl_bytes[:PREFIX])
    struct.pack_into('<I', head, OFF_SIZE, len(webp))
    return bytes(head) + webp


def write_tres(path, frame_res_paths, fps):
    n = len(frame_res_paths)
    lines = ['[gd_resource type="AnimatedTexture" load_steps=%d format=3]' % (n + 1), '']
    for i, p in enumerate(frame_res_paths):
        lines.append('[ext_resource type="CompressedTexture2D" path="%s" id="%d_a"]' % (p, i + 1))
    lines += ['', '[resource]', 'frames = %d' % n, 'speed = %s' % float(fps)]
    for i in range(n):
        lines.append('frame_%d/texture = ExtResource("%d_a")' % (i, i + 1))
    open(path, 'w', encoding='utf-8', newline='\n').write('\n'.join(lines) + '\n')


def main():
    job = json.load(open(sys.argv[1], encoding='utf-8'))
    work = job.get('work', os.path.join(os.path.dirname(os.path.abspath(sys.argv[1])), 'build'))
    os.makedirs(work, exist_ok=True)

    repl, adds = [], []
    for j in job['jobs']:
        tpl = open(j['template_ctex'], 'rb').read()
        frames = sorted(f for f in os.listdir(j['frames']) if f.lower().endswith('.png'))
        if j.get('frame_count'):
            frames = frames[:j['frame_count']]
        fps = j.get('fps', 10.0)
        lossy = j.get('lossy', 0)
        tag = j['tag']
        res_paths = []
        for i, fn in enumerate(frames):
            rel = 'anim/%s_%03d.ctex' % (tag, i)
            local = os.path.join(work, '%s_%03d.ctex' % (tag, i))
            if not (os.path.exists(local) and os.path.getsize(local) > PREFIX + 64):
                ctex = wrap_ctex(os.path.join(j['frames'], fn), tpl, lossy)  # WebP 编码较慢，落地后直接复用
                open(local, 'wb').write(ctex)
            adds.append(('res://' + rel, local))
            res_paths.append('res://' + rel)
        tres_local = os.path.join(work, '%s_live.tres' % tag)
        tres_res = 'res://anim/%s_live.tres' % tag
        write_tres(tres_local, res_paths, fps)
        adds.append((tres_res, tres_local))

        imp_src = os.path.join(job['dump'], j['import'])
        s = open(imp_src, encoding='utf-8').read()
        old_path = [ln for ln in s.splitlines() if ln.startswith('path=')][0]
        s = s.replace(old_path, 'path="%s"' % tres_res)
        # 类型要放宽成 Texture2D：写死 CompressedTexture2D 时，替换成 .tres 会解析失败
        s = s.replace('type="CompressedTexture2D"', 'type="Texture2D"')
        imp_local = os.path.join(work, os.path.basename(j['import']))
        open(imp_local, 'w', encoding='utf-8', newline='\n').write(s)
        repl.append(('res://' + j['import'], imp_local))
        print('job %-10s %2d 帧 @%.0ffps -> %s  (原 %s)' % (tag, len(frames), fps, tres_res, old_path))

    cmd = [sys.executable, os.path.join(HERE, 'pck_pack.py'),
           '--src', job['src_pck'], '--index', job['index'], '--data', job['dump'],
           '--out', job['out_pck']]
    for k, v in repl:
        cmd += ['--replace', '%s=%s' % (k, v)]
    for k, v in adds:
        cmd += ['--add', '%s=%s' % (k, v)]
    print('repack ->', job['out_pck'])
    r = subprocess.run(cmd, check=False)
    sys.exit(r.returncode)


if __name__ == '__main__':
    main()
