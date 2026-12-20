# -*- coding: utf-8 -*-
"""把一张立绘按 Live2D-lite 的网格变形烘成一组可循环的帧（PNG 序列）。

变形公式与 index.html 里的顶点着色器一致，只是换成「逆向映射 + 双线性采样」：
对每个输出像素反解 p 使 F(p)=q（F 近似恒等，定点迭代 8 次足够）。

锚点用 rig.json: {"headC":[x,y], "headR":[rx,ry], "neck":[x,y], "hip":[x,y]}

用法:
    python bake_anim.py warden.png --rig rig.json --out frames/ --frames 24 --loop 2.4
"""
import os, json, argparse
import numpy as np
from PIL import Image, ImageFilter

# 与 index.html 默认滑杆一致
GAIN_BREATHE, GAIN_SWAY, GAIN_HEAD, GAIN_FLUTTER = 0.55, 0.60, 0.55, 0.50


def smoothstep(a, b, x):
    t = np.clip((x - a) / (b - a), 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def weight_map(alpha, W, H):
    """R = 轮廓内缩边缘（发丝/衣角行波用），1/4 分辨率 + 模糊，对齐 build_rig.py。"""
    er = Image.fromarray((alpha > 8).astype(np.uint8) * 255, 'L').filter(ImageFilter.MinFilter(9))
    edge = 255.0 - np.array(er, dtype=np.float32)
    q, qh = max(32, round(W / 4)), max(32, round(H / 4))
    img = Image.fromarray(edge.astype(np.uint8), 'L').resize((q, qh), Image.BILINEAR)
    img = img.filter(ImageFilter.GaussianBlur(1.6))
    return np.array(img, dtype=np.float32) / 255.0


def bake(img, rig, frames, loop, seed=0.37):
    W, H = img.size
    src = np.array(img, dtype=np.float32)
    alpha = src[:, :, 3] / 255.0
    rgbp = src[:, :, :3] * alpha[:, :, None]          # 预乘，采样时避免边缘发黑
    edge = weight_map(src[:, :, 3], W, H)

    hip = np.array(rig['hip'], np.float64)
    neck = np.array(rig['neck'], np.float64)
    headC = np.array(rig['headC'], np.float64)
    headR = np.array([max(6.0, rig['headR'][0]), max(6.0, rig['headR'][1])], np.float64)

    yy, xx = np.mgrid[0:H, 0:W].astype(np.float64)
    qx = xx + 0.5
    qy = yy + 0.5

    def deform(px, py):
        """F(p) -> 变形后的坐标，逐像素同构于顶点着色器。"""
        # 参数曲线：全部对 loop 取整数倍，保证首尾无缝
        ph_t = 2.0 * np.pi * phase / loop
        breathe = (0.5 + 0.5 * np.sin(ph_t + seed)) * GAIN_BREATHE
        sway = np.sin(ph_t + seed * 1.6) * GAIN_SWAY
        head = (np.sin(ph_t + seed * 0.9) * 0.75 + np.sin(2 * ph_t + seed) * 0.25) * GAIN_HEAD
        flutter = (0.55 + 0.45 * np.sin(3 * ph_t + seed * 2.1)) * GAIN_FLUTTER
        bob = (np.sin(ph_t + seed) * 0.5 + 0.5) * GAIN_BREATHE * H * 0.004
        pha = ph_t * 2.0 + seed * 6.0

        # 权重
        wHeadY = 1.0 - smoothstep(neck[1] - H * 0.030, neck[1] + H * 0.030, py)
        ed = np.hypot((px - headC[0]) / headR[0], (py - headC[1]) / headR[1])
        wHead = (1.0 - smoothstep(0.82, 1.30, ed)) * wHeadY
        wBody = smoothstep(hip[1] - H * 0.22, hip[1] + H * 0.08, py)
        wBodyN = float(smoothstep(hip[1] - H * 0.22, hip[1] + H * 0.08, neck[1]))

        # 呼吸 + 整体上浮
        up = np.maximum(0.0, hip[1] - py) / max(1.0, H)
        ox = px.copy()
        oy = py - breathe * H * 0.016 * up * (1.0 - wHead * 0.35) - bob

        # 身摆：绕胯的侧倾，权重随高度衰减
        angB = sway * 0.055
        dx, dy = ox - hip[0], oy - hip[1]
        ang = angB * wBody
        c, s = np.cos(ang), np.sin(ang)
        ox = hip[0] + dx * c - dy * s
        oy = hip[1] + dx * s + dy * c

        # 转头：绕（已摆动的）颈点旋转
        angB_n = angB * wBodyN
        cn, sn = np.cos(angB_n), np.sin(angB_n)
        ndx, ndy = neck[0] - hip[0], neck[1] - hip[1]
        neckT = np.array([hip[0] + ndx * cn - ndy * sn, hip[1] + ndx * sn + ndy * cn])
        angH = head * 0.145 * wHead
        dx, dy = ox - neckT[0], oy - neckT[1]
        c, s = np.cos(angH), np.sin(angH)
        ox = neckT[0] + dx * c - dy * s
        oy = neckT[1] + dx * s + dy * c

        # 发丝 / 衣角行波（按 1/4 分辨率权重图采样）
        e = sample2(edge, px, py)
        flx = np.sin(pha * 2.1 + py * 0.020 + px * 0.012)
        fly = np.cos(pha * 1.7 + py * 0.016 - px * 0.017)
        infl = e * flutter * (0.30 + 0.70 * wHead) * (0.55 + 0.45 * np.sin(py * 0.01 + pha))
        ox += flx * infl * W * 0.014
        oy += fly * infl * H * 0.010
        return ox, oy

    def sample2(tex, px, py):
        """双线性采样（px,py 为像素中心坐标）；tex 可为 1/4 分辨率。"""
        th, tw = tex.shape[:2]
        fx = px / W * tw - 0.5
        fy = py / H * th - 0.5
        x0 = np.floor(fx).astype(np.int64); y0 = np.floor(fy).astype(np.int64)
        tx = (fx - x0)[..., None]; ty = (fy - y0)[..., None]
        x0 = np.clip(x0, 0, tw - 1); x1 = np.clip(x0 + 1, 0, tw - 1)
        y0 = np.clip(y0, 0, th - 1); y1 = np.clip(y0 + 1, 0, th - 1)
        if tex.ndim == 2:
            a = tex[y0, x0]; b = tex[y0, x1]; c = tex[y1, x0]; d = tex[y1, x1]
            return (a * (1 - tx[..., 0]) + b * tx[..., 0]) * (1 - ty[..., 0]) + \
                   (c * (1 - tx[..., 0]) + d * tx[..., 0]) * ty[..., 0]
        a = tex[y0, x0]; b = tex[y0, x1]; c = tex[y1, x0]; d = tex[y1, x1]
        top = a * (1 - tx) + b * tx
        bot = c * (1 - tx) + d * tx
        return top * (1 - ty) + bot * ty

    os.makedirs(out_dir, exist_ok=True)
    for i in range(frames):
        phase = loop * i / frames
        px, py = qx.copy(), qy.copy()
        for _ in range(8):                     # 反解 F(p) = q
            fx, fy = deform(px, py)
            px += qx - fx
            py += qy - fy
        col = sample2(rgbp, px, py)
        al = sample2(alpha, px, py)
        a8 = np.clip(al * 255.0 + 0.5, 0, 255)
        rgb = np.where(al[..., None] > 1e-4, col / np.maximum(al[..., None], 1e-4), 0)
        out = np.dstack([np.clip(rgb, 0, 255), a8]).astype(np.uint8)
        Image.fromarray(out, 'RGBA').save(os.path.join(out_dir, 'f%03d.png' % i), optimize=True)
    print('baked %d frames -> %s (%dx%d, loop %.2fs)' % (frames, out_dir, W, H, loop))


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('png')
    ap.add_argument('--rig', required=True)
    ap.add_argument('--out', default='frames')
    ap.add_argument('--frames', type=int, default=24)
    ap.add_argument('--loop', type=float, default=2.4)
    a = ap.parse_args()
    out_dir = a.out
    rig = json.load(open(a.rig, encoding='utf-8'))
    bake(Image.open(a.png).convert('RGBA'), rig, a.frames, a.loop)
