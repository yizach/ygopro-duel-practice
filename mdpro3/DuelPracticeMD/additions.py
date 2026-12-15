"""Temporary card additions are timeline actions, never initial deck edits."""
import hashlib
import struct

from board import describe
from prerelease import MissingCards

ZONES = {2: "手牌", 1: "主卡组顶", 64: "额外卡组"}


class CannotInsert(ValueError):
    """The original decision can be restored without losing its future branch."""


def validate_edit(engine, edit):
    if len(edit) != 3 or any(type(n) is not int for n in edit):
        raise ValueError("临时加卡记录格式错误。")
    seat, zone, code = edit
    if code not in engine.cards:
        raise MissingCards([code])
    if seat not in (0, 1) or zone not in ZONES or (code in engine.extra) != (zone == 64):
        raise ValueError("临时加卡的玩家或区域不正确。")
    if code in engine.tokens:
        raise ValueError("衍生物不能加入手牌或卡组。")


def edit_at(session, step):
    offset = session.doc["points"][step][0]
    if offset:
        action = session.doc["actions"][offset - 1][2]
        if isinstance(action, list):
            return action
    return None


def label(session, step):
    edit = edit_at(session, step)
    if not edit:
        return ""
    seat, zone, code = edit
    who = "我方" if seat == session.doc["human"] else "对手"
    return f"临时加卡 · {session.engine.names[code]} → {who}{ZONES[zone]}"


async def insert(session, step, edit, loading=False):
    """Start on a restored checkpoint or the current checkpoint during file loading."""
    e, doc = session.engine, session.doc
    validate_edit(e, edit)
    seat, zone, code = edit
    human = doc["human"]
    old, actor, prompt, digest, turns, hints, events = session.snapshots[step]
    offset = doc["points"][step][0]
    action = [actor, digest, edit]
    if actor == 2 or (loading and doc["actions"][offset] != action):
        raise ValueError("无法在这个步骤复现加卡。")
    result = e.lib.practice_insert(code, seat, zone)
    if result < 0:
        e.restore(old)
        raise CannotInsert("当前区域已满或正在结算，请换一个步骤。")
    # Keep a pending target list intact. Idle/battle/quick menus are regenerated
    # by the native processor, so a newly legal play is available immediately.
    if result & 256:
        current, packets, _ = e.pump()
        if current != actor or not packets or packets[-1][1][0] != prompt[0]:
            e.restore(old)
            raise CannotInsert("当前选择发生变化，请先完成本次选择再加卡。")
        prompt = packets[-1][1]
    seq = result & 255
    def move(viewer):
        return struct.pack("<BII4BI", 50, code if viewer == seat else 0, 0, seat, zone, seq, 8, 0)
    key = hashlib.sha256(bytes.fromhex(digest) + struct.pack("<BBI", *edit) + prompt).hexdigest()
    point = [offset + 1, key]
    if loading and doc["points"][step + 1] != point:
        raise ValueError("存档的加卡步骤校验失败。")
    image = e.capture(old)
    prev = session.boards[step]
    board = describe(e, image, human, prev.phase, prev, prev.state)
    if not loading:
        session.trim(offset)
    session.peers[1 - human].send(1, move(1 - human))
    await session.bot_sync(112, step + 1)
    if not loading:
        doc["actions"].append(action)
        doc["points"].append(point)
    if hasattr(session, "frames"):
        from recording import addition_frame
        session.frames.append(addition_frame(move(human)))
    session.offset = offset + 1
    session.boards[step + 1] = board
    session.snapshots[step + 1] = image, actor, prompt, key, turns, hints, events
    return step + 1
