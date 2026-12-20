# -*- coding: utf-8 -*-
"""把任意 PNG 封成 Godot 的 .ctex（GST2 + WebP 单 mipmap）。

原理：同一尺寸的现成 .ctex 头部（0..56 字节）里已经写好 w/h/flags/format，
我们只换掉 WebP 数据并回填长度，就能得到引擎认得的贴图。
所以 --template 必须和输入图尺寸一致。

用法:
    python ctex_pack.py in.png out.ctex --template original.ctex
"""
import io, sys, argparse, struct
from PIL import Image

PREFIX = 56  # GST2 头 + 单 mipmap 描述，RIFF 从 56 开始
OFF_SIZE = 52


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('png')
    ap.add_argument('out')
    ap.add_argument('--template', required=True)
    ap.add_argument('--lossy', type=int, default=0, help='>0 用有损 WebP，质量=该值')
    a = ap.parse_args()

    im = Image.open(a.png)
    if im.mode != 'RGBA':
        im = im.convert('RGBA')
    tpl = open(a.template, 'rb').read()
    if tpl[:4] != b'GST2':
        sys.exit('模板不是 GST2')
    tw, th = struct.unpack_from('<II', tpl, 8)
    if (im.width, im.height) != (tw, th):
        sys.exit('尺寸不符: 图 %dx%d, 模板 %dx%d' % (im.width, im.height, tw, th))

    buf = io.BytesIO()
    im.save(buf, 'WEBP', lossless=not a.lossy, quality=a.lossy or 100, method=6)
    webp = buf.getvalue()
    if webp[:4] != b'RIFF':
        sys.exit('WebP 编码异常')

    head = bytearray(tpl[:PREFIX])
    struct.pack_into('<I', head, OFF_SIZE, len(webp))
    open(a.out, 'wb').write(bytes(head) + webp)
    print('%s -> %s (%dx%d, %d bytes)' % (a.png, a.out, im.width, im.height, PREFIX + len(webp)))


if __name__ == '__main__':
    main()
