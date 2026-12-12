"""Build a YRP2 recording for the stock YGOPro replay dialog."""

import hashlib
import lzma
import struct
import time

YRP2 = 0x32707279
VERSION = 0x1362
COMPRESSED, SINGLE_MODE, UNIFORM = 1, 8, 16
MAX_RAW = 0x80000
HEADER = struct.Struct("<6I8s8IB15x")
FILTER = dict(id=lzma.FILTER_LZMA1, preset=5, dict_size=1 << 24, lc=3, lp=0, pb=2, nice_len=32)
PROPERTIES = struct.pack("<BI2xB", 0x5D, 1 << 24, 1)


def _name(text):
    return text.encode("utf-16-le")[:38].ljust(40, b"\0")


def _setup(doc, counts):
    # Normal YRP2 has one start_hand for both players. The native single
    # replay loader can set each player's count separately before start_duel.
    # This helper is data only: no code from the user or the save is evaluated.
    rows = ["Debug.ReloadFieldBegin(0,5)"]
    for seat, deck in enumerate(doc["decks"]):
        rows.append(f"Debug.SetPlayerInfo({seat},8000,{int(counts[seat])},1)")
        for location, cards in zip((1, 64), deck):
            for card in cards:
                rows.append(f"Debug.AddCard({int(card)},{seat},{seat},{location},0,8)")
    rows.append("Debug.ReloadFieldEnd()")
    data = ("\n".join(rows) + "\n").encode("ascii")
    name = "DP_" + hashlib.sha256(data).hexdigest()[:24] + ".inc"
    return name, data


def recording(doc, end, retries):
    if not 0 <= end <= len(doc["actions"]):
        raise ValueError("录像终点超出记录。")
    counts = doc.get("initial_counts", [5, 5])
    body = bytearray()
    for seat in (0, 1):
        body += _name("练习者" if seat == doc["human"] else doc["bot"])
    body += struct.pack("<4I", 8000, counts[0], 1, 5 << 16)
    flags = UNIFORM | COMPRESSED
    helper = None
    if counts[0] != counts[1]:
        flags |= SINGLE_MODE
        helper = _setup(doc, counts)
        path = ("./single/" + helper[0]).encode("ascii")
        body += struct.pack("<H", len(path)) + path
    else:
        # Stored in new_card order (the top card is the last one).
        for deck in doc["decks"]:
            for cards in deck:
                body += struct.pack(f"<I{len(cards)}I", len(cards), *cards)
    for i in range(end):
        if i in retries:
            continue
        response = bytes.fromhex(doc["actions"][i][2])[:255]
        body.append(len(response))
        body += response
    if len(body) > MAX_RAW:
        raise ValueError("本局超过原版录像的 512 KB 上限，请保存练习存档。")
    compressed = lzma.compress(body, format=lzma.FORMAT_RAW, filters=[FILTER])
    stamp = int(doc.get("started_at", time.time()))
    if not 0 < stamp < 2**32:
        stamp = int(time.time())
    header = HEADER.pack(YRP2, VERSION, flags, 0, len(body), stamp, PROPERTIES, *doc["seed"], 1)
    if len(header) + len(compressed) > 65534:
        raise ValueError("压缩后超过原版录像大小限制，请保存练习存档。")
    return header + compressed, helper


def install_setup(game, helper):
    if helper is None:
        return
    name, data = helper
    folder = game / "single"
    folder.mkdir(exist_ok=True)
    path = folder / name
    try:
        with path.open("xb") as f:
            f.write(data)
    except FileExistsError:
        if path.read_bytes() != data:
            raise ValueError("存在同名的起手配置文件，未覆盖。")


def move_saved(game, stage, previous, packet, helper):
    # The stock dialog writes under the isolated client's working directory.
    # Only publish this particular recording and never overwrite a user's file.
    for source in stage.glob("*.yrp"):
        st = source.stat()
        if previous.get(source) == (st.st_mtime_ns, st.st_size) or st.st_size != len(packet):
            continue
        if source.read_bytes() != packet:
            continue
        install_setup(game, helper)
        dest = game / "replay"
        dest.mkdir(exist_ok=True)
        for i in range(1, 10000):
            name = source.name if i == 1 else f"{source.stem} ({i}).yrp"
            path = dest / name
            if path.exists():
                continue
            try:
                # Use exclusive creation for replays on another drive too.
                with path.open("xb") as saved:
                    saved.write(packet)
                if source.read_bytes() == packet:
                    source.unlink()
                return path
            except FileExistsError:
                continue
        raise FileExistsError("录像重名太多，请更换文件名。")
    return None
