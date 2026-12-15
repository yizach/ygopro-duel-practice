import asyncio
import re
import secrets
import struct
import subprocess
import time
from pathlib import Path

import additions
from board import ChainState, active_links, describe, field_links
from clientdir import prepare_bot, client_directory, table_window
from engine import HERE
from prerelease import MissingCards
from recording import names_packet, frame, save_replay

from perspective import mirror, mirror_answer

HOST = struct.pack("<IBBBBB3xiBBH", 0, 2, 0, 5, 1, 0, 8000, 5, 1, 0)


def bot_list(game):
    entries = {}
    for block in (game.parent / "ygopro/bot.conf").read_text(encoding="utf-8-sig").split("\n!")[1:]:
        name, command, *_ = block.splitlines()
        m = re.search(r"(?:^| )Deck=(?:'([^']+)'|([\w-]+))(?: |$)", command)
        if m:
            entries[name.strip()] = m[1] or m[2]
    return entries


def player_deck(path, engine):
    lines = path.read_text(encoding="utf-8-sig").partition("!side")[0].splitlines()
    return split_deck([int(s.strip()) for s in lines if s.strip().isdigit()], engine)


def split_deck(cards, engine):
    # MDPro3 decks may still contain prerelease IDs after the official release.
    cards = [engine.official_ids.get(code, code) for code in cards]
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
        self.seat = None
        self.parked = False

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
        for _ in range(300):
            if self.connected.is_set():
                break
            if self.proc.poll() is not None:
                raise RuntimeError(
                    f"{Path(self.proc.args[0]).name} 启动失败，退出码 {self.proc.returncode}。"
                )
            try:
                async with asyncio.timeout(0.25):
                    await self.connected.wait()
                break
            except TimeoutError:
                continue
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


class Session:
    def __init__(self, engine, doc, display, window=None):
        self.engine, self.doc, self.display = engine, doc, display
        self.peers = [Peer(), Peer()]
        self.starting = None
        self.reset_window = window is not None
        if self.reset_window:
            self.peers[doc["human"]] = window
        self.resume = asyncio.Event()
        self.step = None
        self.paused = False
        self.snapshots = {}
        self.boards = {}
        self.frames = []
        self.phase = 0
        self.ready = False
        self.turns = []
        self.hints = [None, None]
        self.events = [None, None]
        self.chain_state = ChainState()
        self.view_seat = doc["human"]
        self.takeover = False
        self.reveal = False
        self.live_actor = None
        self.opening = [[], []]
        self.custom_deck = None
        self.offset = 0
        self.replay_path = None
        self.saving = False
        self.ended = False

    def take_window(self):
        # Only hand off a live, idle local display. The bot, arena, timeline
        # and responses belong to the previous exercise and must be discarded.
        human = self.doc["human"]
        ui = self.peers[human]
        if (
            self.ready
            and not self.saving
            and ui.proc
            and ui.proc.poll() is None
            and ui.writer
            and not ui.writer.is_closing()
            and not ui.reader.at_eof()
        ):
            self.peers[human] = Peer()
            return ui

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
        human = self.doc["human"]
        ai = 1 - human
        ui, bot = self.peers[human], self.peers[ai]
        prepare_bot(self.engine.game)
        async with asyncio.TaskGroup() as jobs:
            connect = None
            if self.starting is None and not self.reset_window:
                connect = jobs.create_task(self.start_ui(ui))
            await self.prepare_game(bot)
            if target is not None:
                # Rebuild all checkpoints off-screen while Unity creates its scene.
                # This keeps redo direct even when the cursor is near the beginning.
                jobs.create_task(self.drive(0, load_end=len(self.doc["points"]) - 1))
            if self.starting is not None:
                if not self.starting.done():
                    self.display("正在等待 MyCard 牌桌加载完成…")
                prepared = await self.starting
                self.starting = None
                if prepared is None:
                    connect = jobs.create_task(self.start_ui(ui))
                else:
                    ui = self.peers[human] = prepared
                    self.reset_window = True
            if connect:
                await connect
                await self.open_scene(ui)
        if self.reset_window and (ui.proc.poll() is not None or ui.reader.at_eof()):
            ui.close()
            ui = self.peers[human] = Peer()
            await self.start_ui(ui)
            await self.open_scene(ui)
        if self.reset_window:
            ui.send(1, b"\xf1")
        if target is not None:
            await self.cached(target)
        else:
            await self.drive(0)

    async def prepare_game(self, bot):
        doc, e = self.doc, self.engine
        human = doc["human"]
        ai = 1 - human
        game = e.game
        bot_id = doc["bot"]
        extra_args = []
        if bot_id == "Lucky":
            deck = doc["decks"][ai] or self.custom_deck
            extra_args = [",".join(map(str, deck[0] + deck[1]))]
        await bot.start(
            lambda p: [
                HERE / "BotHost.exe",
                bot_id,
                str(p),
                str(e.release.database),
                *extra_args,
            ],
            game.parent / "ygopro/WindBot",
        )
        self.lobby(bot, ai)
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
        e.start(doc)

    async def start_ui(self, peer):
        self.reset_window = False
        game = self.engine.game
        client = await asyncio.to_thread(client_directory, game)
        deck_name = self.doc.get("deck_name", "A Starter Deck")
        if not isinstance(deck_name, str) or deck_name.startswith("-") or "\x00" in deck_name:
            deck_name = "A Starter Deck"
        await peer.start(
            lambda p: [
                client / "MDPro3.exe",
                "-screen-fullscreen",
                "0",
                "-screen-width",
                "1100",
                "-screen-height",
                "640",
                "-logFile",
                str(HERE / "unity.log"),
                "-n",
                "练习者",
                "-h",
                "127.0.0.1",
                "-p",
                str(p),
                "-w",
                "practice",
                "-d",
                deck_name,
                "-j",
            ],
            client,
        )

    def lobby(self, peer, seat):
        doc = self.doc
        peer.send(18, HOST)
        # Only the local practice client is the host.
        peer.send(19, bytes([seat | (0x10 if seat == doc["human"] else 0)]))
        for p in (0, 1):
            name = ("练习者" if p == doc["human"] else doc["bot"]).encode("utf-16-le")[:38]
            peer.send(32, name.ljust(40, b"\0") + bytes([p]))

    async def bot_sync(self, cmd, step):
        bot = self.peers[1 - self.doc["human"]]
        key = struct.pack("<i", step)
        bot.send(cmd, key)
        async with asyncio.timeout(20):
            reply = await bot.receive(cmd)
        if reply != key:
            raise ValueError("AI 快照编号不一致。")

    def reveal_hand(self):
        human = self.doc["human"]
        if self.reveal and self.view_seat == human:
            ai = 1 - human
            cards = self.engine.hand(ai)
            if cards:
                # A client-only update. Neither the core nor WindBot receives this packet.
                packet = bytes([6, ai, 2]) + b"".join(
                    struct.pack("<III4B", 16, 3, c, ai, 2, i, 1) for i, c in enumerate(cards)
                )
                self.peers[human].send(1, packet)

    def send_view(self, body):
        human = self.doc["human"]
        self.peers[human].send(1, body if self.view_seat == human else mirror(body))

    async def open_scene(self, ui, standby=False):
        human = self.doc["human"]
        self.lobby(ui, human)
        ui.send(21)
        # Wait for Unity's new scene and card components before the first
        # response prompt. A reused scene already has these components.
        ui.send(1, b"\xee")
        ui.seat = human
        # Build the scene just once. The first real snapshot supplies both
        # players' exact deck sizes, hands, names and visible board state.
        if standby:
            ui.send(1, struct.pack("<BBBII4H", 4, human, 5, 8000, 8000, 40, 0, 40, 0))
        else:
            ui.send(1, self.start_packet)
        ui.send(1, b"\xef")
        await asyncio.wait_for(ui.receive(21), 65)

    async def prepare_table(self):
        ui = self.peers[self.doc["human"]]
        await self.start_ui(ui)
        await self.open_scene(ui, standby=True)
        ui.send(1, b"\xf0")
        ui.parked = table_window(ui.proc, False)
        return ui

    async def paint(self, seat, image):
        human = self.doc["human"]
        ui = self.peers[human]
        ui.send(1, b"\xee")
        if self.reset_window:
            if ui.seat != human:
                ui.send(1, self.start_packet)
                ui.seat = human
            self.reset_window = False
        self.view_seat = seat
        _, packets = self.engine.view(seat, image)
        links = active_links(field_links(packets[0]), self.chain_state)
        for body in packets:
            self.send_view(body)
            if body[0] == 162:
                ui.send(1, names_packet(self.doc, seat))
                for turn in self.turns:
                    self.send_view(turn)
        self.reveal_hand()
        if links:
            for index, link in enumerate(links, 1):
                # The private display record follows the same seat transform as MSG_CHAINING.
                packet = b"\x46" + link + bytes([index])
                if seat != human:
                    packet = mirror(packet)
                state = 0 if self.chain_state.pending == index else 2 if self.chain_state.solving == index else 1
                ui.send(1, bytes([237, index]) + packet[5:9] + packet[1:5] + bytes([packet[9], state]))
            code = int.from_bytes(links[-1][:4], "little")
            name = self.engine.names.get(code, str(code))
            # BinaryReader.ReadString uses a 7-bit encoded UTF-8 byte count.
            action = "结算中" if self.chain_state.solving else "发动时"
            text = f"C{len(links)}「{name}」{action}".encode()
            size = len(text)
            prefix = bytearray()
            while size >= 128:
                prefix.append((size & 127) | 128)
                size >>= 7
            prefix.append(size)
            ui.send(1, bytes([237, 0]) + prefix + text)
        elif self.events[seat]:
            self.send_view(self.events[seat])
        elif self.phase:
            event = {1: 20, 2: 21, 4: 22, 256: 22, 512: 26}.get(self.phase, 24)
            self.send_view(struct.pack("<BBBI", 2, 1, seat, event))
        self.send_view(self.hints[seat] or struct.pack("<BBBI", 2, 3, seat, 0))
        ui.send(1, b"\xef")
        await asyncio.wait_for(ui.receive(21), 65)
        if ui.parked:
            table_window(ui.proc, True)
            ui.parked = False

    def choose_replay(self, save):
        if self.saving and not self.result.done():
            self.result.set_result(save)

    async def finish(self, end, conceded=False):
        human = self.doc["human"]
        ui = self.peers[human]
        if self.ended or self.saving:
            return
        if conceded and self.step is None:
            # During an AI decision there is no active human prompt. Keep the
            # most recent checkpoint available for saving and browsing.
            self.step = next(
                (i for i in reversed(self.snapshots) if self.doc["points"][i][0] <= end), None
            )
        self.live_actor = 2
        self.paused = False
        self.result = asyncio.get_running_loop().create_future()
        self.saving = True
        self.ready = False
        self.replay_path = None
        winner = bytes((5, 1 - human, 0)) if conceded else self.snapshots[self.step][2]
        result = "平局" if winner[1] == 2 else ("我方胜利" if winner[1] == human else "我方败北")
        if conceded:
            result = "已投降"
        # The native result scene tears down the whole Unity process. Resolve
        # the result in the panel and release just this game's AI and arena.
        bot = self.peers[1 - human]
        if bot.writer:
            bot.writer.close()
        self.engine.close()
        ui.parked = table_window(ui.proc, False)
        self.display(result + " · 请选择是否保存录像")
        try:
            if ui.proc.poll() is None and not ui.writer.is_closing():
                try:
                    ui.send(1, b"\xee")
                    ui.send(1, b"\xef")
                    await asyncio.wait_for(ui.receive(21), 6)
                    ui.send(1, b"\xf0")
                except (OSError, EOFError, Surrender):
                    ui.close()
            status = "对局结束 · 未保存录像"
            if await self.result:
                self.replay_path = save_replay(
                    self.engine.game / "replay", "", self.doc, self.start_packet,
                    self.frames, end, winner,
                )
                status = "录像已保存 · replay/" + self.replay_path.name
        except (OSError, ValueError) as exc:
            status = "录像保存失败 · " + str(exc)
        finally:
            self.saving = False
        if bot.proc and bot.proc.poll() is None:
            try:
                async with asyncio.timeout(1):
                    while bot.proc.poll() is None:
                        await asyncio.sleep(0.04)
            except TimeoutError:
                bot.close()
        # Retain step descriptions for preview. Restoring a completed game
        # rebuilds the engine and AI together from the recorded actions.
        self.frames.clear()
        for step, snapshot in self.snapshots.items():
            self.snapshots[step] = (None, *snapshot[1:])
        self.ended = True
        self.ready = True
        self.display(status)

    async def interruptible(self, action):
        # Keep listening for surrender during pauses and live AI decisions.
        # Save reconstruction has its own connection setup and never uses this.
        ui = self.peers[self.doc["human"]]
        play = asyncio.create_task(action)
        leave = asyncio.create_task(ui.receive(0x14))
        try:
            done, _ = await asyncio.wait((play, leave), return_when=asyncio.FIRST_COMPLETED)
            if leave in done:
                leave.result()
                raise Surrender()
            return play.result()
        finally:
            for t in (play, leave):
                t.cancel()
            await asyncio.gather(play, leave, return_exceptions=True)

    async def cached(self, step, auto=False, delegate=False, preview=False, edit=None):
        self.offset = self.doc["points"][step][0]
        try:
            await self._cached(step, auto, delegate, preview, edit)
        except Surrender:
            await self.finish(self.offset, conceded=True)

    async def _cached(self, step, auto=False, delegate=False, preview=False, edit=None):
        human = self.doc["human"]
        image, actor, prompt, digest, turns, hints, events = self.snapshots[step]
        self.engine.restore(image)
        await self.bot_sync(113, step)
        if edit is not None:
            step = await additions.insert(self, step, edit)
            image, actor, prompt, digest, turns, hints, events = self.snapshots[step]
        ui = self.peers[human]
        if not ui.proc or ui.proc.poll() is not None or ui.reader.at_eof():
            ui.close()
            ui = Peer()
            self.peers[human] = ui
            await self.start_ui(ui)
            await self.open_scene(ui)
        self.turns = list(turns)
        self.phase = self.boards[step].phase
        self.hints = list(hints)
        self.events = list(events)
        self.chain_state = self.boards[step].state
        seat = human if actor == 2 or delegate else actor
        if preview:
            seat = 1 - actor
        await self.paint(seat, image)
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
            await self.interruptible(self.resume.wait())
        self.paused = False
        if preview:
            self.ready = False
            self.step = None
            self.display("正在返回操作方视角")
            await self.paint(actor, image)
            self.step = step
        offset = self.doc["points"][step][0]
        if delegate:
            data = await self.interruptible(self.bot_answer(prompt))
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
        del self.frames[offset + 1 :]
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
        self.live_actor = None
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
                if prompt_seat != actor:
                    raise ValueError("选择方与决斗消息不一致。")
            # Index the visible movie by action offset so rewinds can drop abandoned branches.
            block = b"".join(frame(b) for seat, b in msgs if seat == human and b[0] not in (1, 5))
            if actor == human and prompt[0] != 1:
                block += frame(prompt)
            if offset == len(self.frames):
                self.frames.append(block)
            else:
                self.frames[offset] = block
            # Render the opening deal as a single board. Until the first play,
            # do the same for phase-only transitions after a declined chain.
            # Keep all prompts, engine actions, AI messages and replay frames.
            opening = not loading and offset == 0
            fast_phase = (
                not loading
                and len(self.turns) == 1
                and self.phase in (1, 2)
                and any(b[0] == 41 for _, b in msgs)
                and all(b[0] in (2, 3, 6, 7, 41) for _, b in msgs)
            )
            redraw = opening or fast_phase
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
                if not loading and not redraw and seat == self.view_seat and body[0] != 5:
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
                    if redraw:
                        seat = actor if control and not skip_empty else self.view_seat
                        await self.paint(seat, image)
                    if actor == 2:
                        self.ready = True
                        self.step = step
                        self.live_actor = 2
                        await self.finish(offset)
                        return
                    if control and not skip_empty:
                        if self.view_seat != actor:
                            self.display("正在切换到对手" if actor == ai else "正在切回我方")
                            await self.paint(actor, image)
                        elif not redraw:
                            self.reveal_hand()
                        self.step = step
            elif redraw:
                await self.paint(self.view_seat, e.capture())
            if not loading and not control and not redraw:
                self.reveal_hand()
            if skip_empty:
                data = struct.pack("<i", -1)
            elif loading and (actor == human or offset in doc.get("manual", [])):
                data = bytes.fromhex(doc["actions"][offset][2])
            elif control:
                data = await self.ask(actor, prompt)
            else:
                answer = self.bot_answer(prompt)
                data = await answer if loading else await self.interruptible(answer)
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
