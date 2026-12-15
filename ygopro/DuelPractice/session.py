import asyncio
import re
import secrets
import struct
import subprocess
import time
from pathlib import Path

import additions
from board import ChainState, active_links, describe, field_links
from clientdir import prepare_bot, client_directory, dismiss_query
from engine import HERE
from prerelease import MissingCards
from recording import recording, move_saved
from perspective import canonical_phase, mirror, mirror_answer

HOST = struct.pack("<IBBBBB3xiBBH", 0, 2, 0, 5, 1, 0, 8000, 5, 1, 0)


def bot_list(game):
    entries = {}
    for block in (game / "bot.conf").read_text(encoding="utf-8-sig").split("\n!")[1:]:
        name, command, *_ = block.splitlines()
        m = re.search(r"(?:^| )Deck=(?:'([^']+)'|([\w-]+))(?: |$)", command)
        if m:
            entries[name.strip()] = m[1] or m[2]
    return entries


def player_deck(path, engine):
    lines = path.read_text(encoding="utf-8-sig").partition("!side")[0].splitlines()
    return split_deck([int(s.strip()) for s in lines if s.strip().isdigit()], engine)


def split_deck(cards, engine):
    missing = set(cards).difference(engine.cards)
    if missing:
        raise MissingCards(missing)
    main = [x for x in cards if x not in engine.extra]
    extra = [x for x in cards if x in engine.extra]
    if not (5 <= len(main) <= 60 and len(extra) <= 15):
        raise ValueError("练习支持 5～60 张主卡和最多 15 张额外卡。")
    return [main, extra]


def arrange(main, chosen):
    remaining = main.copy()
    if len(chosen) > 5:
        raise ValueError("起手最多选择 5 张。")
    for code in chosen:
        if code not in remaining:
            raise ValueError("预选的卡片已不在主卡组中或数量不足，请重新选择。")
        remaining.remove(code)
    secrets.SystemRandom().shuffle(remaining)
    main[:] = remaining + list(reversed(chosen))


def new_game(bot, deck, human):
    return dict(
        format=1,
        bot=bot,
        human=human,
        seed=[secrets.randbits(32) for _ in range(8)],
        decks=[deck, None] if human == 0 else [None, deck],
        actions=[],
        points=[],
    )


def validate(doc, engine, bots):
    if doc["format"] != 1 or doc["bot"] not in bots.values() or doc["human"] not in (0, 1):
        raise ValueError("存档版本或 AI 不兼容。")
    if len(doc["seed"]) != 8 or any(type(n) != int or not 0 <= n < 2**32 for n in doc["seed"]):
        raise ValueError("随机种子损坏。")
    if len(doc["decks"]) != 2 or any(
        len(d) != 2 or split_deck(d[0] + d[1], engine) != d for d in doc["decks"]
    ):
        raise ValueError("存档卡组损坏。")
    point_offsets = {pt[0] for pt in doc["points"]}
    for index, (who, digest, answer) in enumerate(doc["actions"]):
        if isinstance(answer, list):
            additions.validate_edit(engine, answer)
            if who not in (0, 1) or index not in point_offsets or index + 1 not in point_offsets:
                raise ValueError("加卡操作缺少前后步骤。")
            continue
        if who not in (0, 1) or len(digest) != 64 or not 1 <= len(bytes.fromhex(answer)) <= 256:
            raise ValueError("操作记录损坏。")
    initial = doc.get("initial_counts", [5, 5])
    if (
        not isinstance(initial, list)
        or len(initial) != 2
        or any(type(n) != int or not 0 <= n <= 5 for n in initial)
    ):
        raise ValueError("起手张数损坏。")
    manual = doc.get("manual", [])
    if not isinstance(manual, list) or any(
        type(i) != int or not 0 <= i < len(doc["actions"]) or doc["actions"][i][0] == doc["human"]
        for i in manual
    ):
        raise ValueError("对手操作记录损坏。")
    prev = -1
    for index, digest in doc["points"]:
        if not prev < index <= len(doc["actions"]) or len(digest) != 64:
            raise ValueError("步数记录损坏。")
        prev = index
    if not 0 <= doc["cursor"] < len(doc["points"]):
        raise ValueError("存档步数损坏。")


class Surrender(Exception):
    pass


class Peer:
    def __init__(self):
        self.proc = self.writer = self.server = None
        self.connected = asyncio.Event()
        self.pending_size = None

    def accept(self, reader, writer):
        if self.writer:
            writer.close()
            return
        self.reader, self.writer = reader, writer
        self.connected.set()

    async def start(self, args, cwd):
        for _ in range(40):
            port = secrets.randbelow(15000) + 12000
            try:
                self.server = await asyncio.start_server(self.accept, "127.0.0.1", port)
                break
            except OSError:
                pass
        if not self.server:
            raise OSError("无法打开本地练习端口。")
        self.proc = subprocess.Popen(
            args(port),
            cwd=cwd,
            creationflags=subprocess.CREATE_NO_WINDOW,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        for _ in range(350):
            if self.connected.is_set():
                break
            if self.proc.poll() is not None:
                raise RuntimeError(
                    f"{Path(self.proc.args[0]).name} 启动失败，退出码 {self.proc.returncode}。"
                )
            await asyncio.sleep(0.1)
        else:
            raise TimeoutError("等待游戏连接超时。")
        self.server.close()
        await asyncio.wait_for(self.receive(0x12), 15)

    async def receive(self, wanted):
        while True:
            # A navigation request can cancel this read between header and body.
            if self.pending_size is None:
                self.pending_size = struct.unpack("<H", await self.reader.readexactly(2))[0]
            if self.pending_size < 1:
                raise ValueError("游戏返回了空消息。")
            data = await self.reader.readexactly(self.pending_size)
            self.pending_size = None
            if data[0] == wanted:
                return data[1:]
            if data[0] == 0x14:
                raise Surrender()
            if data[0] == 0x13:
                raise EOFError("对局窗口已退出。可从练习面板恢复。")

    def send(self, k, data=b""):
        self.writer.write(struct.pack("<HB", len(data) + 1, k) + data)

    def close(self):
        if self.server:
            self.server.close()
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
        if self.writer:
            self.writer.close()


def allows_field_reset(prompt):
    # The stock client closes card lists and options on the next field update.
    # Forced chains have no yes/no dialog.
    kind = prompt[0]
    if kind == 16:
        return any(prompt[13 + i * 14] for i in range(prompt[2]))
    if kind == 15:
        return prompt[3] == prompt[4] == 1
    return kind in (10, 11, 14, 18, 24, 26)


class Session:
    def __init__(self, engine, doc, display):
        self.engine, self.doc, self.display = engine, doc, display
        self.peers = [Peer(), Peer()]
        self.resume = asyncio.Event()
        self.step = None
        self.paused = False
        self.snapshots = {}
        self.boards = {}
        self.phase = 0
        self.shown_turn = None
        self.shown_phase = None
        self.query_open = False
        self.command_bar = False
        self.can_reuse = False
        self.ready = False
        self.turns = []
        self.hints = [None, None]
        self.events = [None, None]
        self.chain_state = ChainState()
        self.restored_pending = 0
        self.view_seat = doc["human"]
        self.takeover = False
        self.reveal = False
        self.live_actor = None
        self.opening = [[], []]
        self.custom_deck = None
        self.retries = set()
        self.offset = 0
        self.replay_path = None
        self.replay_setup = None
        self.saving = False

    def close(self):
        for p in self.peers:
            p.close()
        self.engine.close()

    async def run(self, target=None):
        self.doc.setdefault("started_at", int(time.time()))
        try:
            await self._run(target)
        except Surrender:
            await self.finish(self.offset, conceded=True)

    async def _run(self, target=None):
        doc, e = self.doc, self.engine
        human = doc["human"]
        ai = 1 - human
        game = e.game
        bot_id = doc["bot"]
        ui, bot = self.peers[human], self.peers[ai]
        extra_args = []
        if bot_id == "Lucky":
            deck = doc["decks"][ai] or self.custom_deck
            extra_args = [",".join(map(str, deck[0] + deck[1]))]
        prepare_bot(self.engine.game)
        async with asyncio.TaskGroup() as jobs:
            jobs.create_task(self.start_ui(ui))
            jobs.create_task(
                bot.start(
                    lambda p: [
                        HERE / "BotHost.exe",
                        bot_id,
                        str(p),
                        str(e.release.database),
                        *extra_args,
                    ],
                    game / "WindBot",
                )
            )
        for p, peer in enumerate(self.peers):
            self.lobby(peer, p)
        deckdata = await asyncio.wait_for(bot.receive(2), 20)
        if doc["decks"][ai] is None:
            n, side = struct.unpack_from("<II", deckdata)
            if n > 75 or len(deckdata) != 8 + 4 * (n + side):
                raise ValueError("AI 卡组格式异常。")
            doc["decks"][ai] = split_deck(struct.unpack_from(f"<{n}I", deckdata, 8), e)
            for seat, d in enumerate(doc["decks"]):
                arrange(d[0], self.opening[int(seat != human)])
        sizes = [len(zone) for d in doc["decks"] for zone in d]
        self.start_packet = struct.pack("<BBBII4H", 4, human, 5, 8000, 8000, *sizes)
        bot.send(21)
        bot.send(1, struct.pack("<BBBII4H", 4, ai, 5, 8000, 8000, *sizes))
        if target is None:
            ui.send(21)
            ui.send(1, self.start_packet)
        e.start(doc)
        if target is not None:
            # Portable saves rebuild engine and AI checkpoints once, off-screen.
            # Materialize through the furthest recorded step so redo is direct too.
            end = len(doc["points"]) - 1
            await self.drive(0, load_end=end)
            await self.cached(target, initial=True)
        else:
            await self.drive(0)

    async def start_ui(self, peer):
        game = self.engine.game
        await peer.start(
            lambda p: [game / "ygopro.exe", "-h", "127.0.0.1", "-p", str(p), "-j"],
            client_directory(game),
        )

    def lobby(self, peer, seat):
        doc = self.doc
        peer.send(18, HOST)
        # Host mode lets Cancel dismiss the replay dialog without creating
        # an unwanted _LastReplay file. The AI keeps its regular seat.
        peer.send(19, bytes([seat | (0x10 if seat == doc["human"] else 0)]))
        for p in (0, 1):
            name = ("练习者" if p == doc["human"] else doc["bot"]).encode("utf-16-le")[:38]
            peer.send(32, name.ljust(40, b"\0") + bytes([p]))

    async def bot_sync(self, cmd, step):
        bot = self.peers[1 - self.doc["human"]]
        key = struct.pack("<i", step)
        bot.send(cmd, key)
        if await asyncio.wait_for(bot.receive(cmd), 20) != key:
            raise ValueError("AI 快照编号不一致。")

    async def discard_query(self, ui):
        # Navigation has already cancelled the live response reader. Consume
        # the old dialog's answer locally, without passing it to the duel.
        for _ in range(3):
            if not dismiss_query(ui.proc):
                break
            try:
                await asyncio.wait_for(ui.receive(1), 0.25)
                return True
            except asyncio.TimeoutError:
                continue
            except (ConnectionError, EOFError):
                break
        return False

    def mark_prompt(self, prompt):
        self.command_bar = (prompt[0] == 10 and prompt[-1] != 0) or (
            prompt[0] == 11 and prompt[-2] != 0
        )
        self.can_reuse = allows_field_reset(prompt)
        self.query_open = prompt[0] in (12, 13, 16) and not self.can_reuse

    def reveal_hand(self):
        human = self.doc["human"]
        if self.reveal and self.view_seat == human:
            ai = 1 - human
            cards = self.engine.hand(ai)
            if cards:
                # A client-only update. Neither the core nor WindBot receives this packet.
                packet = bytes([6, ai, 2]) + b"".join(struct.pack("<III", 12, 1, c) for c in cards)
                self.peers[human].send(1, packet)

    def send_view(self, body):
        # ReloadField already pushed the activating card. A later MSG_CHAINED
        # for that same choice would push it twice on the classic client.
        if self.restored_pending and body[0] in (70, 71, 74):
            pending, self.restored_pending = self.restored_pending, 0
            if body[0] == 71 and body[1] == pending:
                return
        human = self.doc["human"]
        self.peers[human].send(1, body if self.view_seat == human else mirror(body))

    async def paint(self, seat, image, reset=False, finished=None):
        human = self.doc["human"]
        ui = self.peers[human]
        switching = seat != self.view_seat
        # Keep one client seat. Only opening the window or rewinding the
        # turn counter needs a fresh MSG_START.
        if reset:
            ui.send(21)
        if reset or self.shown_turn > len(self.turns):
            ui.send(1, self.start_packet)
            self.shown_turn = 0
            self.shown_phase = None
        self.view_seat = seat
        if switching or reset:
            for position in (0, 1):
                name = "练习者" if (seat ^ position) == human else self.doc["bot"]
                ui.send(32, name.encode("utf-16-le")[:38].ljust(40, b"\0") + bytes([position]))
        for packet in self.turns[self.shown_turn :]:
            self.send_view(packet)
        _, packets = self.engine.view(seat, image)
        raw_links = field_links(packets[0])
        links = active_links(raw_links, self.chain_state)
        if len(raw_links) != len(links):
            header = packets[0][:-(1 + 15 * len(raw_links))]
            packets[0] = header + bytes([len(links)]) + b"".join(links)
        for body in packets:
            if body[0] == 41:
                body = canonical_phase(body)
                if body == self.shown_phase:
                    continue
                self.shown_phase = body
            self.send_view(body)
        self.reveal_hand()
        self.restored_pending = self.chain_state.pending if links else 0
        if not links:
            if self.events[seat]:
                self.send_view(self.events[seat])
            elif self.phase:
                event = {1: 20, 2: 21, 4: 22, 256: 22, 512: 26}.get(self.phase, 24)
                self.send_view(struct.pack("<BBBI", 2, 1, seat, event))
        self.send_view(self.hints[seat] or struct.pack("<BBBI", 2, 3, seat, 0))
        if finished:
            self.send_view(finished)
        ui.send(24, struct.pack("<BxH", human, 0))
        await asyncio.wait_for(ui.receive(21), 40)
        self.shown_turn = len(self.turns)

    async def finish(self, end, conceded=False):
        human = self.doc["human"]
        ui = self.peers[human]
        self.live_actor = 2
        self.command_bar = self.query_open = self.paused = self.can_reuse = False
        self.saving = True
        self.ready = False
        self.replay_path = None
        self.replay_setup = None
        if any(isinstance(a[2], list) for a in self.doc["actions"][:end]):
            # A classic YRP contains only responses. It cannot reproduce an
            # out-of-band insertion, so retain a playable practice save instead.
            import json
            import tempfile
            try:
                folder = HERE / "saves"
                folder.mkdir(exist_ok=True)
                cursor = max(i for i, pt in enumerate(self.doc["points"]) if pt[0] <= end)
                if cursor and self.snapshots[cursor][1] == 2:
                    cursor -= 1
                with tempfile.NamedTemporaryFile("w", dir=folder, prefix="临时加卡_",
                                                 suffix=".ygostep", encoding="utf8", delete=False) as out:
                    json.dump(dict(self.doc, cursor=cursor), out, ensure_ascii=False)
                status = "原版录像不支持中途加卡，已自动保存练习 · saves/" + Path(out.name).name
            except OSError as exc:
                status = "练习自动保存失败，请使用「保存此步」 · " + str(exc)
            self.saving = False
            self.ready = True
            self.display(status)
            if not ui.writer.is_closing():
                ui.send(22)
            return
        self.display("对局结束 · 请在游戏窗口保存或取消录像")
        if conceded:
            self.send_view(bytes((5, 1 - self.view_seat, 0)))
        stage = HERE / "client/replay"
        try:
            packet, helper = recording(self.doc, end, self.retries)
            stage.mkdir(exist_ok=True)
            before = {p: (p.stat().st_mtime_ns, p.stat().st_size) for p in stage.glob("*.yrp")}
            ui.send(23, packet)
            # Native STOC_REPLAY blocks until Save/Cancel (or auto-save).
            # The ordered acknowledgment only arrives after the file is closed.
            ui.send(24, struct.pack("<BxH", human, 0))
            try:
                await ui.receive(21)
            except (EOFError, ConnectionError, asyncio.IncompleteReadError, Surrender):
                pass
            self.replay_path = move_saved(self.engine.game, stage, before, packet, helper)
            if self.replay_path and helper:
                self.replay_setup = helper[0]
            status = (
                "录像已保存 · replay/" + self.replay_path.name
                if self.replay_path
                else "对局结束 · 未保存录像"
            )
        except (ValueError, OSError) as exc:
            status = "录像未归档 · " + str(exc)
        finally:
            self.saving = False
        self.ready = True
        self.display(status)
        if not ui.writer.is_closing():
            ui.send(22)

    async def wait_paused(self, ui):
        # Surrender is also available in the game while browsing a checkpoint.
        play = asyncio.create_task(self.resume.wait())
        leave = asyncio.create_task(ui.receive(0x14))
        try:
            done, _ = await asyncio.wait((play, leave), return_when=asyncio.FIRST_COMPLETED)
            if leave in done:
                leave.result()
                raise Surrender()
        finally:
            for t in (play, leave):
                t.cancel()
            await asyncio.gather(play, leave, return_exceptions=True)

    async def cached(self, step, initial=False, auto=False, delegate=False, preview=False, edit=None):
        self.offset = self.doc["points"][step][0]
        try:
            await self._cached(step, initial, auto, delegate, preview, edit)
        except Surrender:
            await self.finish(self.offset, conceded=True)

    async def _cached(self, step, initial=False, auto=False, delegate=False, preview=False, edit=None):
        human = self.doc["human"]
        image, actor, prompt, digest, turns, hints, events = self.snapshots[step]
        self.engine.restore(image)
        await self.bot_sync(113, step)
        if edit is not None:
            step = await additions.insert(self, step, edit)
            image, actor, prompt, digest, turns, hints, events = self.snapshots[step]
        ui = self.peers[human]
        if self.query_open:
            self.can_reuse = await self.discard_query(ui)
        if self.command_bar and not (auto and step == self.step and not delegate):
            # Use a local UI barrier on both sides of the discarded input.
            # In particular, never feed a cancelled command to engine.answer.
            if ui.proc and ui.proc.poll() is None:
                ui.send(24, struct.pack("<BxH", human, 0))
                await asyncio.wait_for(ui.receive(21), 40)
                if dismiss_query(ui.proc, clear_commands=True):
                    try:
                        await asyncio.wait_for(ui.receive(1), 0.25)
                    except TimeoutError:
                        # The final paint barrier drops any queued late response.
                        pass
        self.command_bar = False
        self.query_open = False
        reset = initial or not self.can_reuse or not ui.proc or ui.proc.poll() is not None
        if reset and not initial:
            ui.close()
            ui = Peer()
            self.peers[human] = ui
            await self.start_ui(ui)
            self.lobby(ui, human)
        self.turns = list(turns)
        self.phase = self.boards[step].phase
        self.hints = list(hints)
        self.events = list(events)
        self.chain_state = self.boards[step].state
        seat = human if actor == 2 or delegate else actor
        if preview:
            seat = 1 - actor
        await self.paint(seat, image, reset, prompt if actor == 2 else None)
        self.can_reuse = actor != 2
        self.step = step
        self.live_actor = actor
        self.paused = actor != 2 and not auto
        self.ready = not delegate
        self.resume.clear()
        if self.paused:
            self.display("已恢复局面")
        if actor == 2:
            await self.finish(self.offset)
            return
        if not auto:
            await self.wait_paused(ui)
        self.paused = False
        if preview:
            self.ready = False
            self.step = None
            self.display("正在返回操作方视角")
            await self.paint(actor, image)
            self.step = step
        offset = self.doc["points"][step][0]
        if delegate:
            data = await self.bot_answer(prompt)
        else:
            data = await self.ask(actor, prompt)
        if prompt[0] in (14, 15, 18, 20, 23, 24, 26):
            self.hints[actor] = None
        self.apply(offset, actor, digest, data, not delegate)
        await self.drive(offset + 1)

    async def ask(self, actor, prompt):
        ui = self.peers[self.doc["human"]]
        self.live_actor = actor
        self.ready = True
        self.mark_prompt(prompt)
        self.display("等待你的选择")
        # Expose optional responses even if the default client would skip
        # a chain with zero special candidates. The engine prompt stays intact.
        if actor != self.doc["human"] and prompt[0] == 16 and prompt[2] and not prompt[3]:
            prompt = prompt[:3] + b"\x01" + prompt[4:]
        self.send_view(prompt)
        data = await ui.receive(1)
        return mirror_answer(prompt, data) if actor != self.doc["human"] else data

    async def bot_answer(self, prompt):
        bot = self.peers[1 - self.doc["human"]]
        bot.send(1, prompt)
        return await asyncio.wait_for(bot.receive(1), 45)

    def trim(self, offset):
        doc = self.doc
        del doc["actions"][offset:]
        self.retries = {i for i in self.retries if i < offset}
        doc["manual"] = [i for i in doc.get("manual", []) if i < offset]
        doc["points"][:] = [pt for pt in doc["points"] if pt[0] <= offset]
        keep = len(doc["points"]) - 1
        if any(i > keep for i in self.snapshots):
            for i in list(self.snapshots):
                if i > keep:
                    del self.snapshots[i]
                    del self.boards[i]
            self.peers[1 - doc["human"]].send(114, struct.pack("<i", keep))

    def apply(self, offset, actor, digest, data, controlled=False):
        doc = self.doc
        if not 1 <= len(data) <= 256:
            raise ValueError("选择长度异常。")
        manual = controlled and actor != doc["human"]
        entry = [actor, digest, data.hex()]
        if (
            offset == len(doc["actions"])
            or doc["actions"][offset] != entry
            or manual != (offset in doc.get("manual", []))
        ):
            if offset < len(doc["actions"]):
                self.trim(offset)
            doc["actions"].append(entry)
            if manual:
                doc.setdefault("manual", []).append(offset)
        self.engine.answer(data)
        self.step = None
        self.ready = False
        self.can_reuse = False
        self.query_open = False
        self.live_actor = None
        self.command_bar = False
        self.display("正在结算")

    async def drive(self, offset, load_end=None):
        doc = self.doc
        e = self.engine
        human = doc["human"]
        ai = 1 - human
        loading = load_end is not None
        while True:
            self.offset = offset
            actor, msgs, digest = e.pump()
            known = offset < len(doc["actions"])
            if known and doc["actions"][offset][:2] != [actor, digest]:
                raise ValueError(f"第 {offset + 1} 次选择未能复现。请检查卡库与脚本版本。")
            prompt = b""
            if actor != 2:
                prompt_seat, prompt = msgs.pop()
                if prompt == b"\x01" and offset:
                    self.retries.add(offset - 1)
                if prompt_seat != actor:
                    raise ValueError("选择方与决斗消息不一致。")
            for seat, body in msgs:
                if seat == human and 70 <= body[0] <= 74:
                    self.chain_state = self.chain_state.advance(body)
                if body[0] in (40, 41, 53, 54, 55, 60, 61, 62, 63, 64, 65, 70, 71, 74, 90, 91, 92, 100, 110):
                    self.events[seat] = None
                if seat == human and body[0] == 40:
                    self.turns.append(body)
                    self.phase = 0
                if seat == human and body[0] == 41:
                    self.phase = int.from_bytes(body[1:], "little")
                if body[:2] == bytes((2, 3)):
                    self.hints[seat] = body
                if body[:2] == bytes((2, 1)):
                    self.events[seat] = body
                if body[0] == 5:
                    prompt = body
                if seat == ai:
                    self.peers[ai].send(1, body)
                if not loading and seat == self.view_seat:
                    if body[0] == 41:
                        self.shown_phase = canonical_phase(body)
                    self.send_view(body)
            points = doc["points"]
            step = next((i for i, pt in enumerate(points) if pt[0] == offset), None)
            meaningful = actor != 2 and not (prompt[0] == 16 and prompt[2] == 0)
            control = actor == human or (
                actor == ai and not loading and self.takeover and meaningful
            )
            skip_empty = (
                actor == human
                and not meaningful
                and self.view_seat == ai
                and self.takeover
                and not loading
            )
            if control and actor == ai and step is None and known:
                self.trim(offset)
                known = False
            stable = actor == 2 or control or step is not None
            if stable:
                if step is None:
                    if loading or (points and points[-1][0] >= offset):
                        raise ValueError("存档缺少步骤。")
                    step = len(points)
                    points.append([offset, digest])
                if points[step][1] != digest:
                    raise ValueError("存档的决斗状态校验失败。")
                await self.bot_sync(112, step)
                previous = self.snapshots.get(step - 1)
                image = e.capture(previous[0] if previous else None)
                self.boards[step] = describe(e, image, human, self.phase, self.boards.get(step - 1), self.chain_state)
                self.snapshots[step] = (
                    image,
                    actor,
                    prompt,
                    digest,
                    tuple(self.turns),
                    tuple(self.hints),
                    tuple(self.events),
                )
                while loading and step < load_end and known and isinstance(doc["actions"][offset][2], list):
                    step = await additions.insert(self, step, doc["actions"][offset][2], loading=True)
                    offset += 1
                    image, actor, prompt, digest = self.snapshots[step][:4]
                    known = offset < len(doc["actions"])
                    if known and doc["actions"][offset][:2] != [actor, digest]:
                        raise ValueError("存档中加卡后的操作未能复现。")
                if load_end == step:
                    return
                if actor == 2 and loading:
                    raise ValueError("存档在目标步骤前已结束。")
                if not loading:
                    self.shown_turn = len(self.turns)
                    if actor == 2:
                        self.ready = True
                        self.step = step
                        self.live_actor = 2
                        self.can_reuse = False
                        await self.finish(offset)
                        return
                    if control and not skip_empty:
                        if self.view_seat != actor:
                            self.display("正在切换到对手" if actor == ai else "正在切回我方")
                            await self.paint(actor, image)
                        else:
                            self.reveal_hand()
                        self.step = step
            if not loading and not control:
                self.reveal_hand()
            if skip_empty:
                data = struct.pack("<i", -1)
            elif loading and (actor == human or offset in doc.get("manual", [])):
                data = bytes.fromhex(doc["actions"][offset][2])
            elif control:
                data = await self.ask(actor, prompt)
            else:
                data = await self.bot_answer(prompt)
                if known and offset not in doc.get("manual", []) and isinstance(doc["actions"][offset][2], str):
                    data = bytes.fromhex(doc["actions"][offset][2])
            if prompt[0] in (14, 15, 18, 20, 23, 24, 26):
                self.hints[actor] = None
            if loading:
                e.answer(data)
            else:
                self.apply(offset, actor, digest, data, control)
            offset += 1
            await asyncio.sleep(0)
