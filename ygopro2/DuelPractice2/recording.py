"""YGOPro2 packet-stream recording from the original player's perspective."""

from pathlib import Path
import re
import struct
import time


def names_packet(doc, seat):
    a, b = "练习者", doc["bot"]
    if seat != doc["human"]:
        a, b = b, a
    return (
        b"\xeb"
        + b"".join(x.encode("utf-16-le")[:98].ljust(100, b"\0") for x in (a, "---", a, b, "---", b))
        + struct.pack("<I", 5)
    )


def frame(msg):
    return struct.pack("<BI", msg[0], len(msg) - 1) + msg[1:]


def save_replay(folder, title, doc, start, frames, end, winner):
    # Never use the practice client's own movie log: it includes old branches
    # and camera changes. Only serialize the committed game packets.
    folder.mkdir(exist_ok=True)
    title = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", title).strip(" .")[:88].rstrip(" .")
    if title.lower().endswith(".yrp3d"):
        title = title[:-6].rstrip(" .")
    if not title or Path(title).is_reserved() or title.casefold() == "-lastreplay":
        title = time.strftime("练习_%Y%m%d_%H%M%S")
    data = bytearray(frame(start) + frame(names_packet(doc, doc["human"])))
    for offset in range(end + 1):
        data.extend(frames[offset])
    data.extend(frame(winner))
    for n in range(1, 10000):
        path = folder / ((title if n == 1 else f"{title} ({n})") + ".yrp3d")
        try:
            with path.open("xb") as out:
                out.write(data)
            return path
        except FileExistsError:
            continue
    raise OSError("同名录像过多，请换一个名字。")
