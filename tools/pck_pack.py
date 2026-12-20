# -*- coding: utf-8 -*-
"""Godot 4 .pck 重打包器：替换 / 新增 / 删除包内文件，目录与 MD5 全部重算。

设计要点：**原封不动地保留每个文件在包里的位置**（按索引里的 off 就地覆盖），
新增或尺寸变化的文件追加到数据区尾部。这样未改动的字节一个都不动，
无改动重打包的结果与原包逐字节相同（可用 --verify 自检）。

用法:
    python pck_dump.py SigilsAndOaths.pck pck_index.json pck_raw
    python pck_pack.py --src SigilsAndOaths.pck --index pck_index.json --data pck_raw \
        --out SigilsAndOaths-mod.pck \
        --replace "res://path/in/pack.ctex=local/new.ctex" \
        --add     "res://new/file.png=local/file.png" \
        --drop    "res://unwanted.ctex"
    python pck_pack.py ... --verify        # 无改动重打包，校验与原包 hash 相同

包格式（pack_format_version 4）：112 字节头 + 数据区 + 目录（到尾）。
目录项: u32 plen(路径长度按 4 对齐) + path + u64 off + u64 size + 16B md5 + u32 flags
off 相对 file_base（本包 112）。头部偏移 24 是 file_base，偏移 32 是目录起始偏移。
"""
import os, sys, json, struct, hashlib, argparse

HDR = 112
OFF_FILEBASE = 24
OFF_DIR = 32



def norm(p):
    """把 res://a/b、/a/b、a/b 统一成 a/b（包内相对路径）。"""
    p = p.strip()
    if p.startswith('res://'):
        p = p[6:]
    return p.lstrip('/')

def pad4(b):
    return b + b'\x00' * ((4 - len(b) % 4) % 4)


def align16(n):
    return (n + 15) // 16 * 16


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--src', required=True)
    ap.add_argument('--index', required=True)
    ap.add_argument('--data', required=True, help='pck_dump.py 导出目录')
    ap.add_argument('--out', required=True)
    ap.add_argument('--replace', action='append', default=[], metavar='RES=LOCAL')
    ap.add_argument('--add', action='append', default=[], metavar='RES=LOCAL')
    ap.add_argument('--drop', action='append', default=[], metavar='RES')
    ap.add_argument('--job', help='作业清单 JSON：{"replace":{res:local}, "add":[[res,local],...], "drop":[...]}')
    ap.add_argument('--verify', action='store_true', help='无改动重打包并与原包逐字节比对')
    a = ap.parse_args()

    idx = json.load(open(a.index, encoding='utf-8'))
    entries = idx['entries']
    doff = idx['dir_offset']
    base = struct.unpack_from('<Q', b'', 0)[0] if False else HDR

    # 数百个替换/新增用命令行传会撞 Windows 32767 字符上限，走 --job 清单文件
    if a.job:
        job = json.load(open(a.job, encoding='utf-8'))
        a.replace = list(a.replace) + ['%s=%s' % (k, v) for k, v in (job.get('replace') or {}).items()]
        a.add = list(a.add) + ['%s=%s' % (r, l) for r, l in (job.get('add') or [])]
        a.drop = list(a.drop) + list(job.get('drop') or [])

    repl, drops = {}, set()
    for s in a.replace:
        k, v = s.split('=', 1)
        repl[norm(k)] = v
    adds = []
    for s in a.add:
        k, v = s.split('=', 1)
        adds.append((norm(k), v))
    for s in a.drop:
        drops.add(norm(s))

    buf = bytearray(doff - base)          # 原数据区，原样保留
    recs = []
    for e in entries:
        p = e['path'].lstrip('/')
        if p in drops:
            continue
        off, size = e['off'], e['size']
        if p in repl:
            blob = open(repl[p], 'rb').read()
            if len(blob) == size and off + size <= len(buf):
                # 尺寸不变 -> 就地覆盖，位置不动
                buf[off:off + size] = blob
                recs.append((p, off, size, hashlib.md5(blob).digest(), e['flags']))
                continue
            # 放不下 -> 追加到尾部
            start = align16(len(buf))
            buf.extend(b'\x00' * (start - len(buf)))
            buf.extend(blob)
            recs.append((p, start, len(blob), hashlib.md5(blob).digest(), e['flags']))
            continue
        src = os.path.join(a.data, p)
        blob = open(src, 'rb').read()
        if len(blob) != size:
            sys.exit('导出文件尺寸不符: %s (磁盘 %d, 索引 %d)' % (p, len(blob), size))
        buf[off:off + size] = blob
        recs.append((p, off, size, hashlib.md5(blob).digest(), e['flags']))

    # 新增文件一律追加到尾部
    existing = {r[0] for r in recs}
    for p, local in adds:
        blob = open(local, 'rb').read()
        start = align16(len(buf))
        buf.extend(b'\x00' * (start - len(buf)))
        buf.extend(blob)
        flags = 0
        recs.append((p, start, len(blob), hashlib.md5(blob).digest(), flags))
        existing.add(p)

    new_doff = base + len(buf)
    hdr = bytearray(open(a.src, 'rb').read(HDR))
    if hdr[:4] != b'GDPC':
        sys.exit('不是 pck：头 4 字节应为 GDPC')
    struct.pack_into('<Q', hdr, OFF_FILEBASE, base)
    struct.pack_into('<Q', hdr, OFF_DIR, new_doff)

    out = open(a.out, 'wb')
    out.write(hdr)
    out.write(buf)
    out.write(struct.pack('<I', len(recs)))
    for p, off, size, digest, flags in recs:
        pb = pad4(p.encode('utf-8'))
        out.write(struct.pack('<I', len(pb)))
        out.write(pb)
        out.write(struct.pack('<QQ', off, size))
        out.write(digest)
        out.write(struct.pack('<I', flags))
    out.close()

    size = os.path.getsize(a.out)
    print('写入 %d 个文件 -> %s (%.1f MB)' % (len(recs), a.out, size / 1048576))
    if a.verify:
        h1 = hashlib.sha256(open(a.src, 'rb').read()).hexdigest()
        h2 = hashlib.sha256(open(a.out, 'rb').read()).hexdigest()
        print('原包 sha256', h1)
        print('新包 sha256', h2)
        print('逐字节一致' if h1 == h2 else '不同（%+d 字节）' % (size - os.path.getsize(a.src)))


if __name__ == '__main__':
    main()
