import struct
W = H = 80
N = 24
pal = [(250, 245, 230), (220, 60, 50), (60, 60, 70), (0, 0, 0)]

def lzw(idx, min_size=2):
    clear, end = 1 << min_size, (1 << min_size) + 1
    out, bits, buf = bytearray(), 0, 0
    def emit(code, size):
        nonlocal bits, buf
        buf |= code << bits; bits += size
        while bits >= 8:
            out.append(buf & 255); buf >>= 8; bits -= 8
    size = min_size + 1; table = {(i,): i for i in range(clear)}; nxt = end + 1
    emit(clear, size); w = ()
    for c in idx:
        wc = w + (c,)
        if wc in table: w = wc; continue
        emit(table[w], size)
        if nxt < 4096:
            table[wc] = nxt; nxt += 1
            if nxt > (1 << size) and size < 12: size += 1
        else:
            emit(clear, size); size = min_size + 1; table = {(i,): i for i in range(clear)}; nxt = end + 1
        w = (c,)
    if w: emit(table[w], size)
    emit(end, size)
    if bits: out.append(buf & 255)
    return bytes(out)

g = bytearray(b"GIF89a" + struct.pack("<HHBBB", W, H, 0x81, 0, 0))
for c in pal: g += bytes(c)
g += b"\x21\xff\x0bNETSCAPE2.0\x03\x01\x00\x00\x00"
for f in range(N):
    t = f / N; floor = H - 6; r = max(3, W // 12)
    y = floor - r - int((H * 0.6) * (1 - (2 * t - 1) ** 2))
    idx = []
    for j in range(H):
        for i in range(W):
            if j == floor: idx.append(2)
            elif (i - W // 2) ** 2 + (j - y) ** 2 <= r * r: idx.append(1)
            else: idx.append(0)
    g += b"\x21\xf9\x04\x00\x04\x00\x00\x00" + b"\x2c" + struct.pack("<HHHHB", 0, 0, W, H, 0) + b"\x02"
    data = lzw(idx)
    for k in range(0, len(data), 255):
        g += bytes([len(data[k:k + 255])]) + data[k:k + 255]
    g += b"\x00"
g += b"\x3b"
open("rig.gif", "wb").write(g)
