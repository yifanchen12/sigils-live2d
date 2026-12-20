# -*- coding: utf-8 -*-
"""从 cast 大图切单体角色；用肤色连通域定位脸与颈，标定 Live2D-lite 骨骼锚点。"""
import json, os, glob, re
import numpy as np
import cv2
from PIL import Image, ImageFilter, ImageDraw

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SRC = os.environ.get('SIGILS_EXTRACT') or os.path.join(ROOT, 'extract')
OUT = os.environ.get('SIGILS_MODELS') or os.path.join(ROOT, 'models')
LANE = 512
os.makedirs(OUT, exist_ok=True)
os.makedirs(os.path.join(OUT, 'wmap'), exist_ok=True)

# 人工校准结果（查看器「导出 overrides」得到），坐标就是模型本地像素
OVRP = os.path.join(os.path.dirname(OUT), 'rig_overrides.json')
OVR = {}
if os.path.exists(OVRP):
    try:
        OVR = json.load(open(OVRP, encoding='utf-8'))
        print('overrides:', len(OVR), 'models')
    except Exception as e:
        print('overrides load failed:', e)

sheets = []
for f in sorted(glob.glob(os.path.join(SRC, 'cast-*.png'))):
    m = re.match(r'cast-(\d+)\.png', os.path.basename(f))
    if not m:
        continue
    im = Image.open(f)
    w, h = im.size
    if w >= 1024 or (w == 512 and h == 512):
        sheets.append((int(m.group(1)), f, w, h))


LAST_DIAG = {}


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


def _band(rowc, y0, Hb):
    """最靠上的显著局部极大 → 在跌到自身 55% 处截断，得到「脸带」。"""
    peak = float(rowc.max())
    if peak < 6:
        return None
    idxs = [i for i in range(2, len(rowc) - 2)
            if rowc[i] >= rowc[i - 1] and rowc[i] >= rowc[i + 1] and rowc[i] >= 0.45 * peak]
    i0 = idxs[0] if idxs else None
    if i0 is None:
        i0 = int(rowc.argmax())
        if rowc[i0] < 0.45 * peak:
            return None
    thr = 0.55 * float(rowc[i0])
    a = i0
    while a > 0 and rowc[a - 1] >= thr:
        a -= 1
    b = i0
    while b < len(rowc) - 1 and rowc[b + 1] >= thr:
        b += 1
    if (b - a) < max(6, int(0.030 * Hb)):
        return None
    return a, b


def _runs(flags):
    out = []
    i = 0
    n = len(flags)
    while i < n:
        if flags[i]:
            j = i
            while j < n and flags[j]:
                j += 1
            out.append((i, j))
            i = j
        else:
            i += 1
    return out


def eyes_in(y0, y1, cx, W, msk, sk, vch):
    """头框里是否有「一对暗块」——真脸必有眼睛，花枝/旗徽/星盘没有。"""
    xa = int(max(0, cx - 0.20 * W))
    xb = int(min(W, cx + 0.20 * W)) + 1
    y0 = int(max(0, y0))
    y1 = int(min(vch.shape[0], y1))
    if y1 - y0 < 8 or xb - xa < 8:
        return False
    sfill = float(sk[y0:y1, xa:xb].mean())
    if sfill < 0.20:      # 真脸是实心肤色块；花枝/旗徽/星盘是稀疏装饰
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
    """返回 (headTop, chinY, headCx, headRx, headRy) 或 None。

    这些立绘里长枪、旗幡、花枝、星盘常比头顶还高，但它们的包围盒会把
    「头部在上 1/4」这个假设直接作废。所以不从比例出发，从像素出发：

      1) 头的上沿 = 第一个「轮廓够宽(>=0.11W) 且 中段有肤色(>=0.035W)」的行。
         枪杆只有十来像素宽、旗幡不是肤色，都会被挡掉。
      2) 从这一行开始，头中轴 = 该行肤色重心；往下走到肤色带持续衰减处 = 下巴。
      3) 下巴到头顶的高度硬夹在 0.11~0.23Hb，防止再漂到胸口。
    """
    H_, W_ = sk.shape if sk.ndim == 2 else sk.shape[:2]
    row_a = msk.sum(axis=1).astype(np.float32)

    # 全局肤色重心，用来做「中段」窗口的起点
    allx = np.where(sk)[1]
    if len(allx) < 200:
        return None
    gx = float(np.median(allx))

    vch = cv2.cvtColor(rgb, cv2.COLOR_RGB2HSV)[:, :, 2].astype(np.int16)
    cands = []
    cx = gx
    for y in range(y_top, min(H_, int(y_top + 0.55 * Hb))):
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
    # 从上往下找第一行「窗口里有一对眼睛」的：举起的弓/锤/旗杆虽然够宽，
    # 但没有眼睛，会被一路跳过，直到真正的脸。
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


rigs = []
ci = 0
for idx, f, w, h in sheets:
    im = Image.open(f).convert('RGBA')
    lanes = max(1, round(w / LANE))
    for lane in range(lanes):
        x0, x1 = lane * LANE, min((lane + 1) * LANE, w)
        sub = im.crop((x0, 0, x1, h))
        al = np.array(sub)[..., 3]
        ys, xs = np.where(al > 20)
        if len(xs) < 50:
            continue
        bx0, bx1, by0, by1 = xs.min(), xs.max(), ys.min(), ys.max()
        pad = 6
        cx0, cy0 = max(0, bx0 - pad), max(0, by0 - pad)
        cx1, cy1 = min(sub.width, bx1 + pad + 1), min(sub.height, by1 + pad + 1)
        ch = sub.crop((cx0, cy0, cx1, cy1))
        W, H = ch.size
        arr = np.array(ch)
        msk = arr[..., 3] > 20
        ys, xs = np.where(msk)
        y_top, y_bot = int(ys.min()), int(ys.max())
        Hb = y_bot - y_top
        W_GLOBAL = W
        skm = skin_mask(arr[..., :3].copy(), msk)
        hb = head_box(skm, msk, arr[..., :3], y_top, Hb, W)
        if hb:
            head_top, chin, head_cx, head_rx, head_ry = hb
            head_cy = head_top + head_ry
            src = 'skin'
        else:
            # 兜底：镰刀/旗幡把 bbox 顶高了，0.085~0.255Hb 是空气。
            # 改在「躯干中轴」上找第一段厚肤色带，作为脸的上沿。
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
            print('FB2', 'c%02d' % ci, 'headtop%.2f' % (head_top / max(1, Hb)))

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

        hip_y = y_top + 0.62 * Hb
        lo = msk[int(y_top + 0.45 * Hb):int(y_top + 0.80 * Hb)]
        lx = np.where(lo)[1]
        hip_x = float(lx.mean()) if len(lx) else W / 2

        cid = 'c%02d' % ci
        # 人工校准覆盖（逐字段，写什么改什么）
        ov = OVR.get(cid) or {}
        if ov:
            if ov.get('headC'):
                head_cx, head_cy = float(ov['headC'][0]), float(ov['headC'][1])
            if ov.get('headR'):
                head_rx, head_ry = float(ov['headR'][0]), float(ov['headR'][1])
            # 头部一改，自动检测出来的下巴/颈点就作废了：按新手模重推
            if ov.get('headC') or ov.get('headR'):
                chin = head_cy + head_ry
                if not ov.get('neck'):
                    neck_x, neck_y = head_cx, chin + 0.015 * Hb
                if not ov.get('hip'):
                    hip_y = max(hip_y, neck_y + 0.26 * Hb)
            if ov.get('neck'):
                neck_x, neck_y = float(ov['neck'][0]), float(ov['neck'][1])
            if ov.get('hip'):
                hip_x, hip_y = float(ov['hip'][0]), float(ov['hip'][1])
            src = 'manual'
        ch.save(os.path.join(OUT, cid + '.png'), optimize=True)

        # 权重图：R = 轮廓内缩边缘（发丝/衣角飘动用），1/4 分辨率 + 模糊
        er = Image.fromarray((msk * 255).astype(np.uint8), 'L').filter(ImageFilter.MinFilter(9))
        edge = 255.0 - np.array(er, dtype=np.float32)
        q, qh = max(32, round(W / 4)), max(32, round(H / 4))
        edge_img = Image.fromarray(edge.astype(np.uint8), 'L').resize((q, qh), Image.BILINEAR)
        edge_img = edge_img.filter(ImageFilter.GaussianBlur(1.6))
        ea = np.array(edge_img)
        wmap = Image.merge('RGBA', (edge_img, Image.fromarray(ea * 0), Image.fromarray(ea * 0),
                                    Image.fromarray(np.full(ea.shape, 255, np.uint8))))
        wmap.save(os.path.join(OUT, 'wmap', cid + '.png'), optimize=True)

        rigs.append({
            'id': cid, 'sheet': 'cast-%02d' % idx, 'lane': lane, 'index': ci,
            'file': cid + '.png', 'wmap': 'wmap/' + cid + '.png',
            'w': W, 'h': H, 'src_x': int(x0 + cx0), 'src_y': int(cy0),
            'top': y_top, 'bottom': y_bot,
            'neck': [round(neck_x, 1), round(neck_y, 1)],
            'hip': [round(hip_x, 1), round(hip_y, 1)],
            'headC': [round(head_cx, 1), round(head_cy, 1)],
            'headR': [round(head_rx, 1), round(head_ry, 1)],
            'headW': round(head_rx * 2, 1), 'chin': int(chin), 'headCx': round(head_cx, 1),
            'anchor': src,
        })
        ci += 1

json.dump({'count': len(rigs), 'models': rigs}, open(os.path.join(OUT, 'index.json'), 'w', encoding='utf-8'),
          ensure_ascii=False, indent=1)
print('built', len(rigs), 'models · skin-anchored',
      sum(1 for r in rigs if r['anchor'] == 'skin'), 'fallback',
      sum(1 for r in rigs if r['anchor'] in ('fallback2',)), 'manual',
      sum(1 for r in rigs if r['anchor'] == 'manual'))

# 调试图：颈(红) 胯(蓝) 头椭圆(青)
N = 12
dbg = Image.new('RGBA', (6 * 150, 2 * 150), (20, 21, 26, 255))
d = ImageDraw.Draw(dbg)
for i, r in enumerate(rigs[:N]):
    im = Image.open(os.path.join(OUT, r['file'])).resize((150, 150))
    gx, gy = (i % 6) * 150, (i // 6) * 150
    dbg.alpha_composite(im, (gx, gy))
    s = 150 / r['w']
    nx, ny = r['neck'][0] * s + gx, r['neck'][1] * s + gy
    hx, hy = r['hip'][0] * s + gx, r['hip'][1] * s + gy
    cx2, cy2 = r['headC'][0] * s + gx, r['headC'][1] * s + gy
    rx, ry = r['headR'][0] * s, r['headR'][1] * s
    d.ellipse([cx2 - rx, cy2 - ry, cx2 + rx, cy2 + ry], outline=(80, 220, 220, 220))
    d.ellipse([nx - 2, ny - 2, nx + 2, ny + 2], fill=(255, 60, 60, 255))
    d.ellipse([hx - 2, hy - 2, hx + 2, hy + 2], fill=(70, 160, 255, 255))
dbg.save(os.path.join(ROOT, 'docs', 'debug_anchors.png'))
print('debug ok')
