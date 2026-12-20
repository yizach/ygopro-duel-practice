import asyncio
import copy
import json
import os
import tempfile
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

import additions
from engine import HERE, Engine
from navigation import StepKeys
from clientdir import table_window
from board import chain_text, decision
from prerelease import MissingCards, show_missing
from preview import Browser
from hands import AddCard, HandPicker, bot_deck
from windbot import select_install
from session import Session, new_game, player_deck, validate

GAME = HERE.parent
SAVES = HERE / "saves"
CHOICES = {
    10: "战斗操作",
    11: "主要阶段操作",
    12: "发动效果",
    13: "确认效果",
    14: "选择选项",
    15: "选择卡片",
    16: "连锁询问",
    18: "选择区域",
    19: "选择表示形式",
    20: "选择解放素材",
    22: "选择指示物",
    23: "选择素材",
    24: "选择区域",
    25: "排列顺序",
    26: "选择卡片",
}


def save_file(path, doc, step):
    path = Path(path)
    with tempfile.NamedTemporaryFile("w", dir=path.parent, delete=False, encoding="utf8") as out:
        tmp = Path(out.name)
        try:
            json.dump(dict(doc, cursor=step), out, ensure_ascii=False, separators=(",", ":"))
            out.flush()
            os.fsync(out.fileno())
        except BaseException:
            out.close()
            tmp.unlink(missing_ok=True)
            raise
    try:
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def read_save(path, engine, bots):
    path = Path(path)
    if path.stat().st_size > 32 * 1024 * 1024:
        raise ValueError("存档超过 32 MB。")
    doc = json.loads(path.read_text(encoding="utf-8-sig"))
    validate(doc, engine, bots)
    return doc


class Panel:
    def __init__(self, root):
        self.root = root
        self.step_keys = StepKeys()
        install = select_install(root, GAME, HERE)
        if install is None:
            root.destroy()
            raise SystemExit
        windbot, self.bots = install
        self.engine = Engine(GAME, windbot)
        skipped = self.engine.release.skipped
        if skipped:
            messagebox.showwarning(
                "部分扩展未加载",
                "以下文件无法读取，练习已跳过。请检查文件后重开面板。\n\n"
                + "\n".join(skipped[:8]) + (f"\n共 {len(skipped)} 个文件" if len(skipped) > 8 else ""),
                parent=root,
            )
        self.loop = asyncio.new_event_loop()
        self.task = self.session = self.doc = None
        self.browser = None
        self.last = None
        self.deck_paths = sorted(f for f in (GAME / "deck").rglob("*.ydk") if f.stat().st_size)
        self.deck_names = [
            str(p.relative_to(GAME / "deck").with_suffix("")) for p in self.deck_paths
        ]
        root.title("MDPro3（MyCard 版）· 人机决斗练习")
        root.resizable(False, False)
        root.protocol("WM_DELETE_WINDOW", self.close)
        f = ttk.Frame(root, padding=16)
        f.pack()
        ttk.Label(f, text="人机决斗练习", font=("Microsoft YaHei UI", 16, "bold")).grid(
            row=0, column=0, columnspan=3, sticky="w"
        )
        self.deck = self.choice(f, 1, "我的卡组", self.deck_names)
        config = (GAME / "Data/config.conf").read_text(encoding="utf-8-sig")
        for line in config.splitlines():
            if line.startswith("DeckInUse->") and line[11:] in self.deck_names:
                self.deck.set(line[11:])
        self.bot = self.choice(f, 2, "AI 对手", list(self.bots))
        self.bot.set(next((k for k, v in self.bots.items() if v == "Burn"), next(iter(self.bots))))
        self.other_label = ttk.Label(f, text="对手卡组")
        self.other_label.grid(row=3, column=0, sticky="w", pady=4)
        self.other = ttk.Combobox(f, values=self.deck_names, state="readonly", width=35)
        self.other.grid(row=3, column=1, columnspan=3, sticky="ew")
        self.other.set(self.deck.get())
        self.other.bind("<<ComboboxSelected>>", self.refresh_hands)
        self.seat = self.choice(f, 4, "先后手", ["我方先攻", "我方后攻"])

        def button(row, col, label, command):
            b = ttk.Button(f, text=label, command=command)
            b.grid(row=row, column=col, padx=2, pady=4, sticky="ew")
            return b

        self.swap = button(0, 3, "切换视角", self.switch_view)
        self.openings = [{}, {}]
        self.only_chosen = [{}, {}]
        self.hand_totals = [{}, {}]
        self.pickers = []
        for i, box in enumerate((self.deck, self.bot)):
            b = ttk.Button(f, command=lambda i=i: self.pick_hand(i))
            b.grid(row=5, column=2 * i, columnspan=2, padx=2, pady=(6, 1), sticky="ew")
            self.pickers.append(b)
            box.bind("<<ComboboxSelected>>", self.refresh_hands)
        self.refresh_hands()
        button(6, 0, "开始新练习", self.new)
        button(6, 1, "读取存档", self.load)
        self.pin = tk.BooleanVar(value=False)
        ttk.Checkbutton(
            f,
            text="面板置顶",
            variable=self.pin,
            command=lambda: root.attributes("-topmost", self.pin.get()),
        ).grid(row=6, column=2)
        self.add = button(6, 3, "临时加卡…", self.add_card)
        ttk.Separator(f).grid(row=7, column=0, columnspan=4, sticky="ew", pady=(8, 7))
        self.show_hand = tk.BooleanVar(value=False)
        self.manual = tk.BooleanVar(value=False)
        self.peek = ttk.Checkbutton(
            f, text="显示对手手牌", variable=self.show_hand, command=self.toggle_reveal
        )
        self.peek.grid(row=8, column=0, columnspan=2, sticky="w", padx=3)
        self.take = ttk.Checkbutton(
            f, text="接管对手操作", variable=self.manual, command=self.toggle_control
        )
        self.take.grid(row=8, column=2, columnspan=2, sticky="w", padx=3)
        self.mode = ttk.Label(f, foreground="#215b80", wraplength=375)
        self.mode.grid(row=9, column=0, columnspan=4, sticky="w", pady=(5, 7))
        self.give = button(0, 2, "交还 AI", self.delegate)
        self.commit_replay = button(0, 2, "保存录像", lambda: self.answer_result(True))
        self.cancel_replay = button(0, 3, "放弃录像", lambda: self.answer_result(False))

        self.label = ttk.Label(
            f, text="选择卡组后开始练习", font=("Microsoft YaHei UI", 12, "bold")
        )
        self.label.grid(row=10, column=0, columnspan=4, sticky="w")
        self.status = tk.StringVar(value="每次轮到你作出选择时，记录一个步骤。")
        ttk.Label(f, textvariable=self.status, wraplength=395).grid(
            row=11, column=0, columnspan=4, sticky="w", pady=(2, 8)
        )
        self.prev = button(12, 0, "← 上一步", lambda: self.goto(self.last - 1))
        self.next = button(12, 1, "下一步 →", lambda: self.goto(self.last + 1))
        self.live = button(12, 2, "从这里继续", self.resume)
        self.mark = button(12, 3, "保存此步", self.save)
        ttk.Label(f, text="跳到第几步").grid(row=13, column=0, sticky="w")
        self.jump = ttk.Spinbox(f, from_=0, to=0, width=8)
        self.jump.set(0)
        self.jump.grid(row=13, column=1)
        self.go = button(13, 3, "跳转", self.jump_to)
        self.browse = button(13, 2, "局面预览…", self.browse_steps)
        self.state()
        self.warmup = Session(self.engine, {"human": 0, "bot": "AI"}, self.update)
        self.starting = self.loop.create_task(self.prepare_table())
        self.tick()
        self.keep_loading_hidden()

    def keep_loading_hidden(self):
        # Unity can show the window again after creating its graphics device.
        if self.warmup and (not self.session or self.session.starting is not None):
            peer = self.warmup.peers[0]
            if peer.proc and peer.proc.poll() is None:
                peer.parked = table_window(peer.proc, False)
            self.root.after(200, self.keep_loading_hidden)

    async def prepare_table(self):
        peer = self.warmup.peers[0]
        self.status.set("正在后台加载 MyCard 牌桌，可先选择卡组和起手。")
        try:
            window = await self.warmup.prepare_table()
        except asyncio.CancelledError:
            peer.close()
            raise
        except Exception as exc:
            peer.close()
            self.status.set("预加载中断，开局时将重试。" + str(exc))
            return None
        if not self.session:
            self.status.set("牌桌已就绪，可开始练习。")
        return window

    def hand_key(self, i):
        if not i:
            return self.deck.get()
        bot = self.bots[self.bot.get()]
        return ("Lucky", self.other.get()) if bot == "Lucky" else bot

    def refresh_hands(self, *_):
        for widget in (self.other_label, self.other):
            if self.bots[self.bot.get()] == "Lucky":
                widget.grid()
            else:
                widget.grid_remove()
        for i, b in enumerate(self.pickers):
            chosen = self.openings[i].get(self.hand_key(i), [])
            total = self.hand_totals[i].get(self.hand_key(i), 5)
            b.config(
                text=("对手起手" if i else "我方起手")
                + "  ·  "
                + (
                    f"只抽 {len(chosen)} 张"
                    if self.only_chosen[i].get(self.hand_key(i))
                    else f"已选 {len(chosen)}/{total}"
                    if chosen
                    else f"随机 {total} 张"
                )
            )

    def pick_hand(self, i):
        try:
            key = self.hand_key(i)
            main = (
                player_deck(self.deck_paths[self.other.current()], self.engine)
                if isinstance(key, tuple)
                else bot_deck(key, self.engine)
                if i
                else player_deck(self.deck_paths[self.deck.current()], self.engine)
            )[0]

            def commit(chosen, exact, total):
                self.hand_totals[i][key] = total
                self.only_chosen[i][key] = exact
                self.openings[i][key] = chosen
                self.refresh_hands()

            self.picker = HandPicker(
                self.root,
                self.engine,
                "对手" if i else "我方",
                main,
                self.openings[i].get(key, []),
                commit,
                self.only_chosen[i].get(key, False),
                self.hand_totals[i].get(key, 5),
            )
        except MissingCards as exc:
            show_missing(self.root, GAME, "无法选择起手", exc)
        except Exception as exc:
            messagebox.showerror("无法选择起手", str(exc))

    def on_opponent(self):
        return (
            self.session
            and self.session.live_actor == 1 - self.doc["human"]
            and self.last is not None
        )

    def toggle_control(self):
        if self.session:
            self.session.takeover = self.manual.get()
            if not self.manual.get() and self.on_opponent():
                self.delegate()
                return
        self.state()

    def delegate(self):
        if self.on_opponent() and self.session.ready:
            self.manual.set(False)
            self.session.takeover = False
            self.goto(self.last, auto=True, delegate=True)

    def previewing(self):
        return (
            self.session
            and self.session.paused
            and self.session.live_actor != self.session.view_seat
        )

    def switch_view(self):
        if self.last is not None and self.session.ready and self.session.live_actor in (0, 1):
            self.goto(self.last, preview=not self.previewing())

    def toggle_reveal(self):
        if self.session:
            self.session.reveal = self.show_hand.get()
            if (
                self.session.ready
                and self.session.view_seat == self.doc["human"]
                and self.session.live_actor in (0, 1)
                and self.last is not None
            ):
                self.goto(self.last, auto=not self.session.paused, preview=self.previewing())
        self.state()

    def choice(self, f, row, title, items):
        ttk.Label(f, text=title).grid(row=row, column=0, sticky="w", pady=4)
        box = ttk.Combobox(f, values=items, state="readonly", width=35)
        box.grid(row=row, column=1, columnspan=3, sticky="ew")
        if items:
            box.current(0)
        return box

    def tick(self):
        self.loop.call_soon(self.loop.stop)
        self.loop.run_forever()
        self.step_keys.poll(self)
        busy = self.session and not self.session.ready and self.task and not self.task.done()
        playing = self.session and not self.session.ended
        delay = 8 if playing else 32
        if busy and not self.session.saving and self.session.starting is None:
            delay = 1
        self.root.after(delay, self.tick)

    def answer_result(self, save):
        if self.session and self.session.saving:
            self.session.choose_replay(save)

    def state(self):
        saving = bool(self.session and self.session.saving)
        for btn in (self.commit_replay, self.cancel_replay):
            if saving:
                btn.grid()
            else:
                btn.grid_remove()
        for btn in (self.give, self.swap):
            if saving:
                btn.grid_remove()
            else:
                btn.grid()
        maximum = len(self.doc["points"]) - 1 if self.doc else -1
        active = self.last is not None and self.session.ready and not self.session.saving
        self.jump.configure(to=max(0, maximum))
        can_browse = active and self.session.ready and bool(self.session.boards)
        if self.browser and (not can_browse or self.browser.current != self.last):
            self.browser.close()
        opp = bool(self.on_opponent())
        if self.session and self.session.live_actor == 2:
            if self.session.saving:
                text = "请在面板上方选择「保存录像」或「放弃录像」。"
            elif self.session.ended:
                text = "本局已结束。可开始新练习。"
                if self.last is not None:
                    text = "本局已结束。可保存步骤、跳转或直接开始下一局。"
            else:
                text = "正在结束本局…"
            self.mode.config(text=text, foreground="#215b80")
        elif self.previewing():
            who = "我方" if opp else "对手"
            self.mode.config(
                text=f"正在查看{who}视角 · 点击「从这里继续」返回操作方", foreground="#a14a0a"
            )
        elif opp:
            self.mode.config(
                text="当前操控对手 · 牌桌下方是对手，可随时交还 AI", foreground="#a14a0a"
            )
        else:
            self.mode.config(
                text="轮到对手选择时自动切换视角，空连锁略过。"
                if self.manual.get()
                else "对手由 AI 操作。想自己交手坑，请提前勾选接管。",
                foreground="#215b80",
            )
        for b, enabled in [
            (self.swap, active and self.session.ready and self.session.live_actor in (0, 1)),
            (self.give, opp and self.session.ready),
            (self.prev, active and self.last > 0),
            (self.next, active and self.last < maximum),
            (self.go, active or bool(self.task and self.task.done() and maximum >= 0)),
            (self.live, self.session and self.session.paused),
            (self.mark, active),
            (self.browse, can_browse),
            (self.add, can_browse and self.session.live_actor in (0, 1)),
        ]:
            b.configure(state="normal" if enabled else "disabled")

    def update(self, status):
        if self.session.saving:
            self.root.deiconify()
            self.root.lift()
        self.last = self.session.step
        if self.on_opponent() and not self.session.takeover:
            if self.session.paused:
                self.manual.set(True)
                self.session.takeover = True
            else:
                self.root.after_idle(self.delegate)
        if self.last is None and self.session.live_actor == 2:
            self.label.config(text="本局已结束" if self.session.ended else "本局结算中")
        if self.last is not None:
            self.label.config(
                text=f"第 {self.last} 步  /  已记录至第 {len(self.doc['points']) - 1} 步"
            )
            self.jump.set(self.last)
            snapshot = self.session.snapshots[self.last]
            prompt = snapshot[2]
            if self.session.live_actor != 2 and prompt and prompt[0] in CHOICES:
                board = self.session.boards[self.last]
                label, options = decision(board, self.engine, prompt, CHOICES[prompt[0]],
                                          not self.on_opponent() or self.session.takeover, brief=True)
                choice = label + (" · " + options if options else "")
                top = chain_text(board, self.engine, brief=True)
                status = f"回合 {len(snapshot[4])} · " + (top + "\n" if top else "") + choice
                added = additions.label(self.session, self.last)
                if added:
                    status = added + "\n" + status
                if self.session.paused:
                    status += "　点击「从这里继续」出牌"
        self.status.set(status)
        self.state()

    def stop(self, keep_window=False):
        window = None
        if self.warmup and (not keep_window or self.session):
            if not self.starting.done():
                self.starting.cancel()
                self.loop.run_until_complete(asyncio.gather(self.starting, return_exceptions=True))
            if not self.session or self.session.starting is not None:
                self.warmup.peers[0].close()
            self.warmup = None
        if self.browser:
            self.browser.close()
        if self.task:
            self.task.cancel()
            self.loop.run_until_complete(asyncio.gather(self.task, return_exceptions=True))
        if self.session:
            if keep_window:
                window = self.session.take_window()
            self.session.close()
            self.loop.run_until_complete(asyncio.sleep(0))
        self.task = self.session = None
        return window

    def start(self, doc, target=None):
        window = self.stop(keep_window=True)
        self.doc = doc
        self.last = None
        self.session = Session(self.engine, doc, self.update, window)
        if self.warmup:
            self.session.starting = self.starting
        if "deck_name" in doc and doc["deck_name"] in self.deck_names:
            self.deck.set(doc["deck_name"])
        self.bot.set(next(name for name, bot_id in self.bots.items() if bot_id == doc["bot"]))
        if doc.get("other_name") in self.deck_names:
            self.other.set(doc["other_name"])
        self.seat.current(doc["human"])
        self.refresh_hands()
        self.session.takeover = self.manual.get()
        self.session.reveal = self.show_hand.get()
        if target is None:
            if doc["bot"] == "Lucky":
                self.session.custom_deck = player_deck(
                    self.deck_paths[self.other.current()], self.engine
                )
            self.session.opening = [
                list(self.openings[i].get(self.hand_key(i), [])) for i in range(2)
            ]
            counts = [5, 5]
            for i, chosen in enumerate(self.session.opening):
                if self.only_chosen[i].get(self.hand_key(i)):
                    counts[i ^ doc["human"]] = len(chosen)
                else:
                    counts[i ^ doc["human"]] = self.hand_totals[i].get(self.hand_key(i), 5)
            doc["initial_counts"] = counts
        self.label.config(text="正在打开练习牌桌")
        self.status.set("正在从存档建立快照…" if target is not None else "正在连接本机 WindBot…")
        self.state()

        async def play():
            try:
                await self.session.run(target)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                self.session.close()
                self.session.ready = False
                self.session.paused = False
                if isinstance(exc, BaseExceptionGroup):
                    exc = exc.exceptions[0]
                if isinstance(exc, MissingCards):
                    show_missing(self.root, GAME, "无法载入卡组", exc)
                self.status.set(
                    "练习已中断。"
                    + (str(exc) or type(exc).__name__)
                    + (" 可用“跳转”恢复已记录步骤。" if self.doc["points"] else "")
                )
                self.root.after_idle(self.state)

        self.task = self.loop.create_task(play())

    def replace_ok(self):
        return (
            not self.doc
            or not self.doc["points"]
            or (self.session and self.session.ended)
            or messagebox.askyesno("切换练习", "当前练习将结束。已另存的步骤可以随时读取。继续吗？")
        )

    def new(self):
        try:
            deck = player_deck(self.deck_paths[self.deck.current()], self.engine)
            doc = new_game(self.bots[self.bot.get()], deck, self.seat.current())
            doc["deck_name"] = self.deck.get()
            if doc["bot"] == "Lucky":
                player_deck(self.deck_paths[self.other.current()], self.engine)
                doc["other_name"] = self.other.get()
            if self.replace_ok():
                self.start(doc)
        except MissingCards as exc:
            show_missing(self.root, GAME, "无法开始练习", exc)
        except Exception as exc:
            messagebox.showerror("无法开始练习", str(exc))

    def browse_steps(self):
        try:
            step = int(self.jump.get())
        except ValueError:
            step = self.last
        if step not in self.session.boards:
            step = self.last
        if self.browser:
            self.browser.close()
        self.browser = Browser(self, step, CHOICES)

    def jump_to(self):
        try:
            self.goto(int(self.jump.get()))
        except ValueError:
            self.status.set("请输入已经记录的步数。")

    def add_card(self):
        if self.last is not None and self.session.ready and self.session.live_actor in (0, 1):
            self.adder = AddCard(self)

    def goto(self, step, auto=False, delegate=False, preview=False, edit=None):
        if self.doc and self.session.ended and step in self.session.snapshots:
            # Reuse the parked scene and rebuild the completed game from memory.
            self.start(self.doc, step)
        elif self.doc and step in self.session.snapshots and self.session.ready:
            if self.task:
                self.task.cancel()
                self.loop.run_until_complete(asyncio.gather(self.task, return_exceptions=True))
            self.last = None
            self.session.ready = False
            self.session.paused = False
            self.status.set("正在交还 AI…" if delegate else "正在恢复局面快照…")
            self.state()

            async def restore():
                try:
                    await self.session.cached(step, auto=auto, delegate=delegate, preview=preview, edit=edit)
                except asyncio.CancelledError:
                    raise
                except additions.CannotInsert as exc:
                    self.session.ready = True
                    self.root.after_idle(self.goto, step)
                    self.root.after_idle(messagebox.showwarning, "未加卡，已保留原局面", str(exc))
                except Exception as exc:
                    self.session.close()
                    self.session.ready = False
                    self.session.paused = False
                    self.status.set("恢复失败：" + (str(exc) or type(exc).__name__))
                    self.root.after_idle(self.state)

            self.task = self.loop.create_task(restore())
        elif self.doc and 0 <= step < len(self.doc["points"]) and self.task.done():
            self.start(self.doc, step)
        else:
            self.status.set("请输入已经记录的步数。")

    def resume(self):
        if self.session and self.session.paused:
            self.session.resume.set()

    def save(self):
        if self.last is None:
            return
        step = self.last
        snapshot = copy.deepcopy(self.doc)
        SAVES.mkdir(exist_ok=True)
        path = filedialog.asksaveasfilename(
            title="保存当前步骤",
            initialdir=SAVES,
            initialfile=f"决斗练习-第{step}步",
            defaultextension=".ygostep",
            filetypes=[("练习存档", "*.ygostep")],
        )
        if path:
            try:
                save_file(path, snapshot, step)
                self.status.set(f"已保存第 {step} 步 · {Path(path).name}")
            except Exception as exc:
                messagebox.showerror("保存失败", str(exc))

    def load(self):
        SAVES.mkdir(exist_ok=True)
        old = self.engine.windbot.parent / "DuelPractice/saves"
        start = SAVES if any(SAVES.glob("*.ygostep")) or not old.is_dir() else old
        path = filedialog.askopenfilename(
            title="读取练习存档", initialdir=start, filetypes=[("练习存档", "*.ygostep")]
        )
        if path:
            try:
                doc = read_save(path, self.engine, self.bots)
                if self.replace_ok():
                    self.start(doc, doc["cursor"])
            except MissingCards as exc:
                show_missing(self.root, GAME, "读取失败", exc)
            except Exception as exc:
                messagebox.showerror("读取失败", str(exc))

    def close(self):
        if self.replace_ok():
            self.stop()
            self.loop.run_until_complete(self.loop.shutdown_default_executor())
            self.loop.close()
            self.root.destroy()


if __name__ == "__main__":
    # A second launcher click should raise the existing controller, not start
    # another Unity instance writing to the same practice directory.
    import ctypes
    import hashlib
    import sys

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateMutexW.restype = ctypes.c_void_p
    key = hashlib.sha256(str(HERE).casefold().encode()).hexdigest()
    mutex = kernel.CreateMutexW(None, False, "Local\\MDPro3Practice_" + key)
    if mutex and ctypes.get_last_error() == 183:
        user = ctypes.windll.user32
        user.FindWindowW.restype = ctypes.c_void_p
        hwnd = user.FindWindowW("TkTopLevel", "MDPro3（MyCard 版）· 人机决斗练习")
        if hwnd:
            user.ShowWindowAsync(ctypes.c_void_p(hwnd), 9)
            user.SetForegroundWindow(ctypes.c_void_p(hwnd))
        sys.exit(0)
    root = tk.Tk()
    try:
        Panel(root)
        root.mainloop()
    except Exception as exc:
        messagebox.showerror("练习面板启动失败", str(exc))
        raise
