"""Immutable, player-relative descriptions for the recorded decision points."""

import ctypes as C
import struct
from typing import NamedTuple


class Card(NamedTuple):
    code: int
    slot: int
    pos: int
    stats: tuple = ()
    materials: tuple = ()
    counters: int = 0


class Side(NamedTuple):
    lp: int
    deck: int
    hand: tuple
    monsters: tuple
    spells: tuple
    grave: tuple
    removed: tuple
    extra: tuple


class Board(NamedTuple):
    phase: int
    sides: tuple
    chain: tuple

    def visible(self, hand, hidden):
        # Redact once, before indexing names, computing differences or drawing anything.
        mine, other = self.sides

        def mask(cards, show):
            if show:
                return cards
            return tuple(c if c.pos & 0x85 else Card(0, c.slot, c.pos) for c in cards)

        return self._replace(
            sides=(
                mine,
                other._replace(
                    hand=mask(other.hand, hand),
                    monsters=mask(other.monsters, hidden),
                    spells=mask(other.spells, hidden),
                    removed=mask(other.removed, hidden),
                    extra=mask(other.extra, hidden),
                ),
            )
        )


def zone(engine, buf, seat, location):
    # QUERY_CODE, POSITION, ATK/DEF, OVERLAY_CARD and COUNTERS. No incremental cache.
    flags = {4: 0x30303, 8: 0x20003}.get(location, 3)
    size = engine.lib.query_field_card(engine.duel, seat, location, flags, buf, 0)
    start = 0
    while start < size:
        length = struct.unpack_from("<I", buf, start)[0]
        if length < 4 or start + length > size:
            raise ValueError("区域数据长度异常")
        offset = start
        start += length
        if length == 4:
            continue
        actual, code, slot, pos = struct.unpack_from("<II2xBB", buf, offset + 4)
        if actual != flags:
            raise ValueError("卡片信息不完整")
        offset += 16
        stats = materials = ()
        counters = 0
        if location == 4:
            atk, defense, count = struct.unpack_from("<iiI", buf, offset)
            data = engine.cards.get(code)
            link = data and struct.unpack_from("<I", data, 40)[0] & 0x4000000
            stats = (atk,) if link else (atk, defense)
            materials = struct.unpack_from(f"<{count}I", buf, offset + 12)
            offset += 12 + 4 * count
        if location in (4, 8):
            count = struct.unpack_from("<I", buf, offset)[0]
            counters = sum(x >> 16 for x in struct.unpack_from(f"<{count}I", buf, offset + 4))
        yield Card(code, slot, pos, stats, materials, counters)


def describe(engine, image, human, phase, previous):
    # The core writes to its query cache even for position checks. Roll it back
    # before accepting any response, just as we do when repainting the client.
    buf = C.create_string_buffer(262144)
    try:
        size = engine.lib.query_field_info(engine.duel, buf)
        header = buf[:size]
        offset = 2
        sides = [None, None]
        for seat in (0, 1):
            lp = struct.unpack_from("<i", header, offset)[0]
            offset += 4
            for slot in range(15):
                offset += 1 + (2 if slot < 7 else 1) * header[offset]
            deck = header[offset]
            offset += 6
            idx = seat ^ human
            zones = []
            for i, loc in enumerate((2, 4, 8, 16, 32, 64), 2):
                cards = tuple(zone(engine, buf, seat, loc))
                if previous and previous.sides[idx][i] == cards:
                    cards = previous.sides[idx][i]
                zones.append(cards)
            sides[idx] = Side(lp, deck, *zones)
        chain = []
        for i in range(header[offset]):
            code, seat = struct.unpack_from("<I4xB", header, offset + 1 + 15 * i)
            chain.append((seat ^ human, code))
        return Board(phase, tuple(sides), tuple(chain))
    finally:
        engine.restore(image)
