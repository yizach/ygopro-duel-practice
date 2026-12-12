"""Map the two logical seats to one persistent YGOPro client.

The core, WindBot and saved answers always use the original seat numbers.
Only the final, already visibility-filtered UI copy is transformed.
"""

from struct import unpack_from


def canonical_phase(packet):
    # The core distinguishes battle substeps. The table has one BP indicator.
    if packet[0] == 41 and int.from_bytes(packet[1:], "little") in (16, 32, 64, 128):
        return b"\x29\x08\x00"
    return packet


def _swap(buf, pos):
    if buf[pos] in (0, 1):
        buf[pos] ^= 1


def _cards(buf, pos, stride, controller=4):
    count = buf[pos]
    pos += 1
    for off in range(pos, pos + count * stride, stride):
        _swap(buf, off + controller)
    return pos + count * stride


def _queries(buf, pos):
    # Each QUERY block contains an optional position, variable-length
    # relations, and an owner. Card codes, indexes and stat data stay intact.
    while pos < len(buf):
        size = unpack_from("<I", buf, pos)[0]
        if size < 4 or pos + size > len(buf):
            raise ValueError("卡片刷新数据异常。")
        if size > 4:
            flags = unpack_from("<I", buf, pos + 4)[0]
            q = pos + 8
            if flags & 2:
                _swap(buf, q + 4 * (flags & 1))
            q += 4 * (flags & 0x1FFF).bit_count()
            for bit in (0x2000, 0x4000):
                if flags & bit:
                    _swap(buf, q)
                    q += 4
            for bit in (0x8000, 0x10000, 0x20000):
                if flags & bit:
                    n = unpack_from("<I", buf, q)[0]
                    q += 4
                    if bit == 0x8000:
                        for off in range(q, q + n * 4, 4):
                            _swap(buf, off)
                    q += n * 4
            if flags & 0x40000:
                _swap(buf, q)
        pos += size


def _field(buf):
    # MSG_RELOAD_FIELD stores the two players as variable-length sections.
    p = 2
    for seat in range(2):
        p += 4
        for count, width in ((7, 3), (8, 2)):
            for _ in range(count):
                p += width if buf[p] else 1
        p += 6
        if seat == 0:
            middle = p
    buf[2:p] = buf[middle:p] + buf[2:middle]
    for i in range(buf[p]):
        _swap(buf, p + 5 + i * 15)
        _swap(buf, p + 9 + i * 15)


# Single player fields or packed locations in fixed-length game messages.
_OFFSETS = {
    2: (2,),
    5: (1,),
    12: (1, 6),
    23: (2,),
    50: (5, 9),
    53: (5,),
    54: (5,),
    55: (5, 13),
    60: (5,),
    62: (5,),
    64: (5,),
    70: (5, 9),
    93: (1, 5),
    96: (1, 5),
    97: (1, 5),
    101: (3,),
    102: (3,),
    110: (1, 5),
    111: (1, 14),
}
for k in (
    6,
    7,
    10,
    11,
    13,
    14,
    15,
    16,
    18,
    19,
    20,
    22,
    24,
    25,
    26,
    30,
    31,
    32,
    33,
    34,
    35,
    38,
    39,
    40,
    42,
    80,
    81,
    90,
    91,
    92,
    94,
    95,
    100,
    120,
    130,
    131,
    132,
    140,
    141,
    142,
    143,
    160,
    165,
):
    _OFFSETS[k] = (1,)


def mirror(body):
    kind = body[0]
    if kind not in _OFFSETS and kind not in (36, 56, 83, 133, 162):
        return body
    buf = bytearray(body)
    for pos in _OFFSETS.get(kind, ()):
        _swap(buf, pos)
    if kind == 162:
        _field(buf)
    elif kind in (6, 7):
        _queries(buf, 3 if kind == 6 else 4)
    elif kind in (10, 11):
        pos = 2
        for stride in (11, 8) if kind == 10 else (7, 7, 7, 7, 7, 11):
            pos = _cards(buf, pos, stride)
    elif kind in (15, 20):
        _cards(buf, 5, 8)
    elif kind == 16:
        for i in range(buf[2]):
            _swap(buf, 18 + i * 14)
    elif kind == 22:
        _cards(buf, 6, 9)
    elif kind == 23:
        _cards(buf, _cards(buf, 9, 11), 11)
    elif kind == 26:
        _cards(buf, _cards(buf, 6, 8), 8)
    elif kind in (25, 30, 31, 42):
        _cards(buf, 3 if kind == 31 else 2, 7)
    elif kind == 36:
        for pos in range(3, len(buf), 4):
            _swap(buf, pos)
    elif kind == 56:
        buf[1:5] = buf[3:5] + buf[1:3]
    elif kind in (80, 81, 83):
        _cards(buf, 1 if kind == 83 else 2, 4, 0)
    elif kind == 133:
        buf[1] = ((buf[1] & 3) << 2) | ((buf[1] >> 2) & 3)
    return bytes(buf)


def mirror_answer(prompt, data):
    # Only place/disfield answers contain player IDs. All other UI choices
    # are indices into the original ordered lists.
    if prompt[0] not in (18, 24) or len(data) % 3:
        return data
    buf = bytearray(data)
    for pos in range(0, len(buf), 3):
        _swap(buf, pos)
    return bytes(buf)
