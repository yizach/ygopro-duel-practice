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


class ChainState(NamedTuple):
    serial: int = 0
    pending: int = 0
    solving: int = 0
    solved: int = 0

    def advance(self, packet):
        kind = packet[0]
        if kind == 70:
            return ChainState(self.serial + (packet[16] == 1), pending=packet[16])
        if kind == 72:
            return ChainState(self.serial, solving=packet[1])
        if kind == 73:
            return ChainState(self.serial, solved=packet[1])
        if kind in (71, 74):
            return ChainState(self.serial)
        return self


def field_links(header):
    # MSG_RELOAD_FIELD carries current GPS, activation GPS, and description.
    offset = 2
    for _ in range(2):
        offset += 4
        for slot in range(15):
            offset += 1 + (2 if slot < 7 else 1) * header[offset]
        offset += 6
    size = header[offset]
    if len(header) != offset + 1 + 15 * size:
        raise ValueError("连锁记录长度异常")
    return tuple(header[i:i + 15] for i in range(offset + 1, len(header), 15))


def active_links(records, state):
    # MSG_CHAIN_SOLVED may precede removal from current_chain by one choice.
    return records[:state.solved - 1] if state.solved else records


def effect_name(engine, code, desc, location):
    zone = {1: "卡组", 2: "手牌", 4: "怪兽区", 8: "魔陷区", 16: "墓地",
            32: "除外", 64: "额外卡组"}.get(location, "")
    if location & 128:
        zone = "超量素材"
    text = engine.names.get(code, str(code))
    if zone:
        text += f"（{zone}）"
    labels = engine.effects.get(desc >> 4) if desc > 0x7ff else None
    if labels and labels[desc & 15]:
        text += " · " + " ".join(labels[desc & 15].split())
    return text


def chain_text(board, engine, brief=False):
    lines = []
    for i, ((side, code), link) in enumerate(zip(board.chain, board.links), 1):
        label = effect_name(engine, code, int.from_bytes(link[11:], "little"), link[9])
        state = "发动中 " if i == board.state.pending else "结算中 " if i == board.state.solving else ""
        lines.append(f"C{i} {state}{('我方', '对手')[side]} · {label}")
    return " → ".join(lines[-1:] if brief else lines)


def decision(board, engine, prompt, default, show=True, brief=False):
    if not prompt or prompt[0] not in (12, 16):
        return default, ""
    if prompt[0] == 12:
        title = "是否发动效果"
        options = [(0, 0, *struct.unpack_from("<III", prompt, 2))]
    else:
        if not prompt[2]:
            return "无可选响应", ""
        options = [struct.unpack_from("<BBIII", prompt, 12 + 14*i) for i in range(prompt[2])]
        title = "选择必发效果" if any(x[1] for x in options) else (
            "可连锁" if board.chain else "可发动")
    if not show:
        return title, ""
    if prompt[0] == 16 and not board.chain:
        own, other = struct.unpack_from("<II", prompt, 4)
        timing = own | other
        events = {4: "主要阶段结束前", 8: "战斗阶段开始", 16: "战斗阶段结束",
                  64: "召唤时", 128: "特殊召唤时", 256: "反转召唤时", 512: "怪兽盖放后",
                  1024: "魔陷盖放后", 2048: "表示形式改变后", 4096: "攻击宣言时",
                  8192: "伤害步骤", 16384: "伤害计算时", 32768: "连锁结束后"}
        if timing in events:
            title = events[timing] + " · " + title
    labels = []
    # Keep compulsory effects first even when the panel only has room for one.
    for kind, forced, code, gps, desc in sorted(options, key=lambda option: -option[1]):
        prefix = "必发 " if forced else "重置 " if kind == 2 else "操作 " if kind == 1 else ""
        labels.append(prefix + effect_name(engine, code, desc, (gps >> 8) & 255))
    if brief and len(labels) > 1:
        return title, f"{labels[0]} 等 {len(labels)} 项"
    return title, "、".join(labels)


class Board(NamedTuple):
    phase: int
    sides: tuple
    chain: tuple
    links: tuple = ()
    state: ChainState = ChainState()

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


def describe(engine, image, human, phase, previous, state=ChainState()):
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
        links = active_links(field_links(header), state)
        chain = tuple((link[8] ^ human, int.from_bytes(link[:4], "little")) for link in links)
        return Board(phase, tuple(sides), chain, links, state)
    finally:
        engine.restore(image)
