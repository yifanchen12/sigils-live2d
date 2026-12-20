import struct, sys, json

path = sys.argv[1]
data = open(path, 'rb').read()
n = len(data)
count_guess = int(sys.argv[2]) if len(sys.argv) > 2 else 805

def try_parse(p):
    if p + 4 > n:
        return None
    cnt = struct.unpack_from('<I', data, p)[0]
    if cnt != count_guess:
        return None
    off = p + 4
    ents = []
    for _ in range(cnt):
        if off + 4 > n:
            return None
        plen = struct.unpack_from('<I', data, off)[0]
        off += 4
        if plen <= 0 or plen > 4096 or off + plen > n:
            return None
        pth = data[off:off+plen]
        off += plen
        if off + 16 > n:
            return None
        o, s = struct.unpack_from('<QQ', data, off)
        off += 16
        off += 16  # md5
        if off + 4 > n:
            return None
        flags = struct.unpack_from('<I', data, off)[0]
        off += 4
        ents.append({"path": pth.split(b'\x00')[0].decode('utf-8', 'replace'), "off": o, "size": s, "flags": flags})
    if off != n:
        return None
    return ents

found = []
needle = struct.pack('<I', count_guess)
idx = 0
while True:
    i = data.find(needle, idx)
    if i < 0:
        break
    if i > n - 1000000:  # directory must be in last part
        r = try_parse(i)
        if r is not None:
            found.append((i, r))
            break
    idx = i + 1

if not found:
    print("not found")
    sys.exit(1)
startpos, ents = found[0]
print("dir at", startpos, "entries", len(ents), "payload sum", sum(e['size'] for e in ents))
json.dump({"dir_offset": startpos, "entries": ents}, open(sys.argv[3], 'w', encoding='utf-8'), ensure_ascii=False, indent=0)
for e in ents[:20]:
    print(e['size'], e['off'], e['path'])
