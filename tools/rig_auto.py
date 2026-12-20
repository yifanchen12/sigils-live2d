# -*- coding: utf-8 -*-
"""单张立绘的骨骼锚点自动检测（从 tools/build_rig.py 抽出来的可复用版本）。

与 build_rig.py 的区别：不切图、不写模型，只对**任意一张**带 alpha 的立绘算出
`headC / headR / neck / hip`，坐标是**整张图的像素空间**（可直接交给 bake_anim.py）。

用法:
    python rig_auto.py portrait.png            # 打印 JSON
    python rig_auto.py portrait.png --json out.json
"""
import json
import sys

import numpy as np
import cv2
from PIL import Image


def skin_mask(rgb, alpha_mask):
    """肤色：HSV 色相 + RGB 关系双判。G>=B+6 这一条把粉/洋红饰物、花瓣挡在外面。"""
    hsv = cv2.cvtColor(rgb, cv2.COLOR_RGB2HSV)
    H = hsv[:, :, 0].astype(np.int16)
    S = hsv[:, :, 1].astype(np.int16)
    V = hsv[:, :, 2].astype(np.int16)
    R = rgb[:, :, 0].astype(np.int16)
    G = rgb[:, :, 1].astype(np.int16)
    B = rgb[:, :, 2].astype(np.int16)
    hue = ((H <= 22) | (H >= 168))
    sk = (hue & (S >= 16) & (S <= 150) & (V >= 140)
          & (R > 95) & (R >= G) & (G >= B + 6) & ((R - B) >= 18))
    sk = sk & alpha_mask
    sk = cv2.morphologyEx(sk.astype(np.uint8), cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    sk = cv2.morphologyEx(sk, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
    return sk.astype(bool)


def eyes_in(y0, y1, cx, W, msk, sk, vch):
    """头框里是否有「一对暗块」——真脸必有眼睛，花枝/旗徽/星盘没有。"""
    xa = int(max(0, cx - 0.20 * W))
    xb = int(min(W, cx + 0.20 * W)) + 1
    y0 = int(max(0, y0))
    y1 = int(min(vch.shape[0], y1))
    if y1 - y0 < 8 or xb - xa < 8:
        return False
    sfill = float(sk[y0:y1, xa:xb].mean())
    if sfill < 0.20:
        return False
    box = (vch[y0:y1, xa:xb] < 108) & msk[y0:y1, xa:xb] & (~sk[y0:y1, xa:xb])
    dk = cv2.morphologyEx(box.astype(np.uint8), cv2.MORPH_OPEN, np.ones((2, 2), np.uint8))
    n, lab, st, ce = cv2.connectedComponentsWithStats(dk, 8)
    spots = []
    hh = y1 - y0
    for i in range(1, n):
        x, y, w, h, a = st[i]
        if a < 18 or w > 0.13 * W or h > 0.45 * hh:
            continue
        spots.append((float(ce[i][0]), float(ce[i][1]), int(a)))
    for i in range(len(spots)):
        for j in range(i + 1, len(spots)):
            dx = abs(spots[i][0] - spots[j][0])
            dy = abs(spots[i][1] - spots[j][1])
            if 0.055 * W <= dx <= 0.32 * W and dy <= 0.10 * hh:
                if min(spots[i][2], spots[j][2]) * 4 >= max(spots[i][2], spots[j][2]):
                    return True
    return False


def head_box(sk, msk, rgb, y_top, Hb, W):
    """返回 (headTop, chinY, headCx, headRx, headRy) 或 None（详见 build_rig.py 注释）。"""
    H_, W_ = sk.shape if sk.ndim == 2 else sk.shape[:2]
    row_a = msk.sum(axis=1).astype(np.float32)

    allx = np.where(sk)[1]
    if len(allx) < 200:
        return None
    gx = float(np.median(allx))

    vch = cv2.cvtColor(rgb, cv2.COLOR_RGB2HSV)[:, :, 2].astype(np.int16)
    cands = []
    cx = gx
    for y in range(int(y_top), int(min(H_, y_top + 0.55 * Hb))):
        if row_a[y] < 0.11 * W:
            continue
        x0 = int(max(0, cx - 0.22 * W))
        x1 = int(min(W_, cx + 0.22 * W)) + 1
        if sk[y, x0:x1].sum() < 0.035 * W:
            continue
        cands.append(y)
    if not cands:
        return None
    head_top = cands[0]
    for y in cands:
        if eyes_in(y, y + int(0.20 * Hb), cx, W, msk, sk, vch):
            head_top = y
            break

    band = sk[head_top:head_top + max(4, int(0.05 * Hb))]
    bx = np.where(band)[1]
    if len(bx) > 40:
        cx = float(np.median(bx))
    x0 = int(max(0, cx - 0.17 * W))
    x1 = int(min(W_, cx + 0.17 * W)) + 1
    lim = int(min(H_, head_top + 0.42 * Hb))
    rowc = sk[head_top:lim, x0:x1].sum(axis=1).astype(np.float32)
    gp = np.exp(-0.5 * (np.arange(-4, 5) / 1.5) ** 2)
    gp /= gp.sum()
    rowc = np.convolve(rowc, gp, mode='same')
    ref_end = max(3, int(0.09 * Hb))
    v_ref = float(rowc[:ref_end].max())
    if v_ref < 6:
        return None
    chin = None
    for i in range(ref_end, len(rowc)):
        if rowc[i] < 0.50 * v_ref and all(v < 0.70 * v_ref for v in rowc[i:i + 4]):
            chin = head_top + i
            break
    if chin is None:
        chin = head_top + int(0.17 * Hb)
    chin = int(min(max(chin, head_top + 0.11 * Hb), head_top + 0.23 * Hb))

    hh = float(chin - head_top)
    head_top_d = int(np.clip(head_top - 0.06 * hh, y_top, head_top))
    hh = float(chin - head_top_d)
    head_cx = cx
    head_cy = head_top_d + 0.58 * hh
    head_rx = min(0.24 * W, max(9.0, 0.80 * hh))
    head_ry = max(9.0, 0.58 * hh)
    return int(head_top_d), int(chin), head_cx, head_rx, head_ry


def anchors_for(png_path, pad=6):
    """对整张立绘画锚点，返回整图坐标系下的 rig dict + 诊断信息。"""
    im = Image.open(png_path).convert('RGBA')
    arr = np.array(im)
    msk_full = arr[..., 3] > 20
    ys, xs = np.where(msk_full)
    if len(xs) < 50:
        raise SystemExit('alpha 太小，无法定锚点: %s' % png_path)
    bx0, bx1, by0, by1 = xs.min(), xs.max(), ys.min(), ys.max()
    cx0, cy0 = max(0, bx0 - pad), max(0, by0 - pad)
    cx1, cy1 = min(im.width, bx1 + pad + 1), min(im.height, by1 + pad + 1)
    arr = arr[cy0:cy1, cx0:cx1]
    msk = arr[..., 3] > 20
    ys, xs = np.where(msk)
    y_top, y_bot = int(ys.min()), int(ys.max())
    Hb = y_bot - y_top
    H, W = msk.shape
    rgb = arr[..., :3]
    skm = skin_mask(rgb.copy(), msk)

    hb = head_box(skm, msk, rgb, y_top, Hb, W)
    if hb:
        head_top, chin, head_cx, head_rx, head_ry = hb
        head_cy = head_top + head_ry
        src = 'skin'
    else:
        t0 = int(y_top + 0.30 * Hb)
        t1 = int(min(H, y_top + 0.72 * Hb))
        bxs = np.where(msk[t0:t1])[1]
        bx = float(np.median(bxs)) if len(bxs) > 20 else W / 2.0
        s0 = int(max(0, bx - 0.24 * W))
        s1 = int(min(W, bx + 0.24 * W)) + 1
        rlim = int(min(H, y_top + 0.90 * Hb))
        prof = skm[y_top:rlim, s0:s1].sum(axis=1).astype(np.float32)
        gp = np.exp(-0.5 * (np.arange(-4, 5) / 1.6) ** 2)
        gp /= gp.sum()
        prof = np.convolve(prof, gp, mode='same')
        thr = max(9.0, 0.13 * (s1 - s0))
        okr = np.where(prof >= thr)[0]
        if len(okr):
            s_top = y_top + int(okr[0])
            head_top = int(np.clip(s_top - 0.05 * Hb, y_top, y_top + 0.34 * Hb))
        else:
            head_top = int(y_top + 0.16 * Hb)
        chin = int(head_top + 0.23 * Hb)
        hh = max(12.0, chin - head_top)
        sub = skm[head_top:chin, :]
        cs = sub.sum(axis=0).astype(np.float32)
        if cs.sum() > 0:
            sel = np.abs(np.arange(len(cs)) - bx) < 0.30 * W
            cw = np.where(sel, cs, 0)
            head_cx = float((np.arange(len(cs)) * cw).sum() / max(1.0, cw.sum())) if cw.sum() > 0 else bx
        else:
            head_cx = bx
        head_rx = min(0.26 * W, max(10.0, 0.80 * hh))
        head_ry = max(10.0, 0.58 * hh)
        head_cy = head_top + head_ry
        src = 'fallback2'

    # 颈：下巴下方那一小段轮廓的重心（不含外扩道具）
    nb0 = int(min(H - 1, chin))
    nb1 = int(min(H, chin + 0.07 * Hb))
    nrows = msk[nb0:nb1]
    nxs = np.where(nrows)[1]
    if len(nxs) > 20:
        neck_x = float(np.median(nxs))
        neck_y = 0.5 * (nb0 + nb1)
    else:
        neck_x, neck_y = head_cx, chin
    # 披风/长兵器会把「下巴下方轮廓重心」拽偏；头是绕颈点转的，颈点必须在头轴附近
    if abs(neck_x - head_cx) > 0.15 * W:
        neck_x = head_cx

    hip_y = y_top + 0.62 * Hb
    lo = msk[int(y_top + 0.45 * Hb):int(y_top + 0.80 * Hb)]
    lx = np.where(lo)[1]
    hip_x = float(lx.mean()) if len(lx) else W / 2

    rig = {
        'headC': [round(head_cx + cx0, 1), round(head_cy + cy0, 1)],
        'headR': [round(head_rx, 1), round(head_ry, 1)],
        'neck': [round(neck_x + cx0, 1), round(neck_y + cy0, 1)],
        'hip': [round(hip_x + cx0, 1), round(hip_y + cy0, 1)],
        'chin': int(chin + cy0),
        'anchor': src,
        'box': [int(cx0), int(cy0), int(W), int(H)],
        'size': [int(im.width), int(im.height)],
    }
    return rig


if __name__ == '__main__':
    rig = anchors_for(sys.argv[1])
    if '--json' in sys.argv:
        out = sys.argv[sys.argv.index('--json') + 1]
        json.dump(rig, open(out, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    print(json.dumps(rig, ensure_ascii=False))
