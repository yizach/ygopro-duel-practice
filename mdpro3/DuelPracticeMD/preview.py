import additions
"""The step browser only reads descriptions. Jumping is a separate, explicit action."""

from board import chain_text, decision
from collections import Counter
from dataclasses import dataclass
import tkinter as tk
from tkinter import ttk

WHO = ("我方", "对手")
PHASES = {
    0: "开局",
    1: "DP 抽卡",
    2: "SP 准备",
    4: "M1 主要阶段1",
    8: "BP 战斗",
    16: "BP 战斗步骤",
    32: "BP 伤害步骤",
    64: "BP 伤害计算",
    128: "BP 战斗",
    256: "M2 主要阶段2",
    512: "EP 结束阶段",
}
ZONES = ("手牌", "怪兽区", "魔法与陷阱区", "墓地", "除外", "额外卡组")
SCOPES = ("全部", "本步变化", "手牌", "场上", "墓地", "除外", "额外卡组", "连锁")
FONT = "Microsoft YaHei UI"
COLORS = ("#155d80", "#984426")


def compact(items):
    return "、".join(x if n == 1 else f"{x} ×{n}" for x, n in Counter(items).items())


def render_card(zone, card, name):
    code, slot, pos, stats, materials, counters = card
    down = pos & 10
    title = name(code) if code else "未公开"
    if zone == 0:
        return title
    if zone == 1:
        place = f"怪兽 {slot + 1}" if slot < 5 else f"额外怪兽 {slot - 4}"
        action = "攻击" if pos & 3 else "守备"
        title = f"{place}  ·  {title}  {'里侧' if down else ''}{action}"
        if stats:
            title += "  " + "/".join(str(v) if v >= 0 else "?" for v in stats)
    if zone == 2:
        place = ("魔陷 1", "魔陷 2", "魔陷 3", "魔陷 4", "魔陷 5", "场地", "左灵摆", "右灵摆")[slot]
        title = f"{place}  ·  " + (title if not down else ("盖放  " + title if code else "盖放"))
    if zone == 4 and down:
        title = "里侧 " + title
    if zone == 5 and not down:
        title = "表侧 " + title
    if counters:
        title += f"  指示物 ×{counters}"
    if materials:
        title += f"\n    素材 {len(materials)}  ·  " + compact(name(v) for v in materials)
    return title


def changes(board, prev, name):
    if not prev:
        return ["起始局面"]
    lines = []
    for who, side, old in zip(WHO, board.sides, prev.sides):
        if side == old:
            continue
        if side.lp != old.lp:
            lines.append(f"{who} LP {side.lp - old.lp:+}")
        first = len(lines)
        for i, verb in (
            (1, "上场"),
            (2, "魔陷区新增"),
            (3, "墓地新增"),
            (4, "除外"),
            (0, "加入手牌"),
            (5, "加入额外"),
        ):
            cur, prior = side[i + 2], old[i + 2]
            if cur == prior:
                continue
            added = Counter(c.code for c in cur) - Counter(c.code for c in prior)
            if added:
                labels = [name(x) if x else "未公开" for x in added.elements()]
                lines.append(who + verb + " · " + compact(labels))
            elif i in (1, 2):
                for c in cur:
                    if c not in prior:
                        lines.append(who + "场上变化 · " + (name(c.code) if c.code else "盖卡"))
        if first == len(lines):
            for i, zone in enumerate(ZONES, 2):
                count = len(side[i]) - len(old[i])
                if count:
                    lines.append(f"{who}{zone} {count:+}")
            if side.deck != old.deck:
                lines.append(f"{who}卡组 {side.deck - old.deck:+}")
    if prev.chain and (not board.chain or board.state.serial != prev.state.serial):
        lines.append("连锁结束")
    same = prev.state.serial == board.state.serial
    old = len(prev.chain) if same else 0
    if same and len(board.chain) < old:
        lines.append("已处理 " + "、".join(f"C{i}" for i in range(old, len(board.chain), -1)))
    for i in range(old, len(board.chain)):
        action = "发动中" if board.state.pending == i + 1 else "加入连锁"
        lines.append(f"C{i+1} {action} · {name(board.chain[i][1])}")
    if board.state.solving and board.state != prev.state:
        lines.append(f"C{board.state.solving} 结算中")
    elif same and prev.state.pending and not board.state.pending and len(board.chain) == old and old:
        lines.append(f"C{old} 已加入连锁")
    return lines


@dataclass
class Entry:
    title: str
    phase: str
    summary: str
    detail: str
    chain: str
    board: object
    index: dict
    changed: bool


def entry(session, n, board, previous, choices, show_hand=False, show_hidden=False):
    names = session.engine.names

    def name(code):
        return names.get(code, str(code))

    _, actor, prompt, _, turns, _, _ = session.snapshots[n]
    turn = WHO[turns[-1][1] ^ session.doc["human"]] if turns else ""
    phase = PHASES.get(board.phase, "")
    choice = "决斗结束"
    chain = chain_text(board, session.engine)
    if actor in (0, 1):
        other = actor ^ session.doc["human"]
        # Candidate cards are private until activation. Both visibility switches
        # are required to list the opponent's unannounced responses.
        label, options = decision(board, session.engine, prompt, choices.get(prompt[0], "选择操作"),
                                  not other or (show_hand and show_hidden))
        choice = WHO[other] + " · " + label
        if options:
            chain += ("\n" if chain else "") + f"{WHO[other]}{label} · {options}"
    title = f"第 {n} 步    {turn}回合 {len(turns)}    {phase}    {choice}"
    changed_codes = set()

    def changed_name(code):
        changed_codes.add(code)
        return name(code)

    delta = changes(board, previous, changed_name)
    added = additions.label(session, n)
    if added:
        title = f"第 {n} 步    {turn}回合 {len(turns)}    {phase}    {added}"
        delta = [added]
        changed_codes.add(additions.edit_at(session, n)[2])
    if previous and (
        previous.phase != board.phase or len(turns) != len(session.snapshots[n - 1][4])
    ):
        delta.append(f"{turn}回合 {len(turns)} · {phase}")
    detail = "　".join(delta)
    index = {
        "本步变化": detail + " " + " ".join(map(str, changed_codes)),
        "连锁": chain + " " + " ".join(str(c) for _, c in board.chain),
    }
    for i, zone in enumerate(("手牌", "场上", "场上", "墓地", "除外", "额外卡组"), 2):
        for who, side in zip(WHO, board.sides):
            codes = [v for c in side[i] for v in (c.code, *c.materials) if v]
            index[zone] = (
                index.get(zone, "")
                + f" {who}{ZONES[i - 2]} {len(side[i])} "
                + " ".join(f"{name(c)} {c}" for c in codes)
            )
    index["全部"] = (
        title
        + " "
        + " ".join(index.values())
        + " "
        + " ".join(f"LP {s.lp} 卡组 {s.deck}" for s in board.sides)
    )
    index = {k: v.casefold() for k, v in index.items()}
    return Entry(
        title,
        f"{len(turns)} {phase.split(' ')[0]}",
        delta[0] if delta else choice,
        detail,
        chain,
        board,
        index,
        bool(delta),
    )


class Browser(tk.Toplevel):
    def __init__(self, panel, step, choices):
        super().__init__(panel.root)
        self.panel = panel
        self.session = panel.session
        self.current = panel.last
        self.step = step
        self.choices = choices
        self.title("局面预览  ·  选择步骤后跳转")
        self.transient(panel.root)
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.bind("<Escape>", lambda _: self.close())
        self.query = tk.StringVar(self)
        self.scope = tk.StringVar(self, value="全部")
        self.hand = tk.BooleanVar(self, value=panel.show_hand.get())
        self.hidden = tk.BooleanVar(self)
        self.mode = tk.StringVar(self, value="全部步骤")
        self.columnconfigure(0, weight=1)
        self.rowconfigure(1, weight=1)
        bar = ttk.Frame(self, padding=(12, 10, 12, 8))
        bar.grid(row=0, column=0, sticky="ew")
        ttk.Label(bar, text="检索卡名 / 卡号", font=(FONT, 10, "bold")).pack(side="left")
        box = ttk.Combobox(bar, textvariable=self.scope, values=SCOPES, width=9, state="readonly")
        box.pack(side="left", padx=6)
        search = ttk.Entry(bar, textvariable=self.query, width=15)
        search.pack(side="left", fill="x", expand=True)
        search.bind("<Down>", lambda _: self.move(1))
        search.bind("<Up>", lambda _: self.move(-1))
        ttk.Button(bar, text="清空", width=5, command=lambda: self.query.set("")).pack(
            side="left", padx=5
        )
        ttk.Combobox(
            bar,
            textvariable=self.mode,
            state="readonly",
            width=11,
            values=("全部步骤", "只看变化", "各回合末步"),
        ).pack(side="left", padx=4)
        ttk.Separator(bar, orient="vertical").pack(side="left", fill="y", padx=8)
        ttk.Label(bar, text="仅预览时显示").pack(side="left")
        for text, var in (("对手手牌", self.hand), ("对手盖卡、里侧额外和除外牌", self.hidden)):
            ttk.Checkbutton(bar, text=text, variable=var, command=self.build).pack(
                side="left", padx=4
            )

        pane = ttk.Panedwindow(self, orient="horizontal")
        pane.grid(row=1, column=0, sticky="nsew", padx=10)
        left = ttk.Frame(pane, width=330)
        left.pack_propagate(False)
        pane.add(left, weight=0)
        style = ttk.Style(self)
        style.configure("Steps.Treeview", rowheight=27, font=(FONT, 9))
        tree = self.tree = ttk.Treeview(
            left,
            show="headings",
            columns=("num", "phase", "event"),
            selectmode="browse",
            style="Steps.Treeview",
        )
        for col, heading, width in (
            ("num", "步", 46),
            ("phase", "回合", 56),
            ("event", "变化 / 操作", 154),
        ):
            tree.heading(col, text=heading)
            tree.column(
                col,
                width=width,
                minwidth=34,
                stretch=col == "event",
                anchor="w" if col == "event" else "center",
            )
        tree.tag_configure("current", background="#d6eee6", foreground="#135944")
        tree.tag_configure("odd", background="#f2f6f9")
        sb = ttk.Scrollbar(left, command=tree.yview)
        tree.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        tree.pack(fill="both", expand=True)
        tree.bind("<<TreeviewSelect>>", self.select)
        tree.bind("<Double-1>", lambda e: self.jump() if tree.identify_row(e.y) else None)
        tree.bind("<Return>", lambda _: self.jump())
        right = ttk.Frame(pane, padding=(6, 0, 0, 0))
        pane.add(right, weight=1)
        right.columnconfigure((0, 1), weight=1, uniform="seat")
        right.rowconfigure(2, weight=1)
        self.head = ttk.Label(right, font=(FONT, 11, "bold"), foreground="#173c55", anchor="w")
        self.head.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 4))
        notes = ttk.Frame(right)
        notes.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(0, 8))
        info = self.info = tk.Text(
            notes,
            height=2,
            width=1,
            wrap="char",
            bg="#e8f0f6",
            fg="#244862",
            relief="flat",
            font=(FONT, 9),
            padx=8,
            pady=5,
        )
        sb = ttk.Scrollbar(notes, command=info.yview)
        info.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        info.pack(fill="x", expand=True)
        self.cards = []
        self.titles = []
        for col, color in enumerate(COLORS):
            frame = ttk.Frame(right)
            frame.grid(
                row=2, column=col, sticky="nsew", padx=(0 if not col else 4, 4 if not col else 0)
            )
            label = tk.Label(
                frame, bg=color, fg="white", anchor="w", padx=9, pady=6, font=(FONT, 10, "bold")
            )
            label.pack(fill="x")
            self.titles.append(label)
            text = tk.Text(
                frame,
                width=1,
                height=1,
                wrap="char",
                bg="white",
                fg="#1f3042",
                relief="flat",
                font=(FONT, 10),
                padx=9,
                pady=3,
                spacing3=2,
            )
            text.tag_configure("zone", foreground=color, font=(FONT, 9, "bold"), spacing1=6)
            text.tag_configure("empty", foreground="#758698")
            text.tag_configure("hit", background="#ffe3a1", foreground="#56390c")
            sb = ttk.Scrollbar(frame, command=text.yview)
            text.configure(yscrollcommand=sb.set)
            sb.pack(side="right", fill="y")
            text.pack(fill="both", expand=True)
            self.cards.append(text)
        footer = ttk.Frame(self, padding=(12, 9))
        footer.grid(row=2, column=0, sticky="ew")
        self.count = ttk.Label(footer, foreground="#38536a")
        self.count.pack(side="left")
        ttk.Button(footer, text="关闭", width=7, command=self.close).pack(side="right")
        self.go = ttk.Button(footer, width=16, command=self.jump)
        self.go.pack(side="right", padx=6)
        self.forward = ttk.Button(footer, text="后一条 →", command=lambda: self.move(1))
        self.forward.pack(side="right", padx=2)
        self.back = ttk.Button(footer, text="← 前一条", command=lambda: self.move(-1))
        self.back.pack(side="right", padx=2)
        ttk.Button(footer, text="定位当前步", command=self.locate).pack(side="right", padx=6)
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        width, height = min(sw - 32, 1090), min(sh - 96, 680)
        self.minsize(min(width, 870), min(height, 420))
        self.geometry(f"{width}x{height}+{(sw - width) // 2}+{max(0, (sh - height) // 2 - 20)}")
        self.build()
        self.query.trace_add("write", self.filter)
        self.mode.trace_add("write", self.filter)
        self.scope.trace_add("write", self.filter)
        tree.focus_set()
        self.after_idle(self.ensure_visible)

    def close(self):
        self.panel.browser = None
        self.destroy()

    def build(self):
        self.entries = {}
        last_in_turn = {}
        prev = None
        for n, raw in self.session.boards.items():
            board = raw.visible(self.hand.get(), self.hidden.get())
            self.entries[n] = entry(self.session, n, board, prev, self.choices, self.hand.get(), self.hidden.get())
            last_in_turn[len(self.session.snapshots[n][4])] = n
            prev = board
        self.ends = set(last_in_turn.values())
        self.filter()

    def filter(self, *_):
        words = self.query.get().casefold().split()
        scope = self.scope.get()
        mode = self.mode.get()
        self.rows = [
            n
            for n, r in self.entries.items()
            if (mode != "只看变化" or r.changed)
            and (mode != "各回合末步" or n in self.ends)
            and all(w in r.index[scope] for w in words)
        ]
        tree = self.tree
        tree.delete(*tree.get_children())
        for i, n in enumerate(self.rows):
            r = self.entries[n]
            tree.insert(
                "",
                "end",
                iid=str(n),
                values=(("▶" if n == self.current else "") + str(n), r.phase, r.summary),
                tags=("current" if n == self.current else "odd" if i % 2 else "even",),
            )
        if self.rows and self.step not in self.rows:
            self.step = min(self.rows, key=lambda n: abs(n - self.step))
        self.count.config(
            text=f"牌桌在第 {self.current} 步　·　{len(self.rows)} / {len(self.entries)} 条"
        )
        self.ensure_visible()
        self.render()

    def ensure_visible(self):
        if self.rows:
            iid = str(self.step)
            self.tree.selection_set(iid)
            self.tree.focus(iid)
            self.tree.see(iid)

    def locate(self):
        self.mode.set("全部步骤")
        self.query.set("")
        self.step = self.current
        self.ensure_visible()
        self.render()

    def move(self, delta):
        if self.rows:
            i = self.rows.index(self.step) + delta
            if 0 <= i < len(self.rows):
                self.step = self.rows[i]
                self.ensure_visible()
                self.render()
        return "break"

    def select(self, _):
        selected = self.tree.selection()
        if selected and self.step != int(selected[0]):
            self.step = int(selected[0])
            self.render()

    def jump(self):
        if not self.rows:
            return
        n = self.step
        self.close()
        self.panel.goto(n)

    def render(self):
        r = self.entries[self.step] if self.rows else None
        self.head.config(text=r.title if r else "没有匹配的步骤")
        self.go.config(
            text=f"跳到第 {self.step} 步" if r else "跳转", state="normal" if r else "disabled"
        )
        self.back.config(state="normal" if r and self.rows[0] != self.step else "disabled")
        self.forward.config(state="normal" if r and self.rows[-1] != self.step else "disabled")
        self.info.config(state="normal")
        self.info.delete("1.0", "end")
        note = "可输入卡名、卡号、阶段或操作，也可以清空搜索。"
        if r:
            note = r.detail or "与上一步相比，区域内的卡片和 LP 没有变化。"
            if r.chain:
                note = r.chain + ("\n" + r.detail if r.detail else "")
            if self.mode.get() == "各回合末步":
                note = "本回合最后记录的一步  ·  " + note
        self.info.insert("end", note)
        self.info.yview_moveto(0)
        self.info.config(state="disabled")
        names = self.session.engine.names

        def name(code):
            return names.get(code, str(code))

        for i, text in enumerate(self.cards):
            text.config(state="normal")
            text.delete("1.0", "end")
            self.titles[i].config(text=WHO[i])
            if r:
                side = r.board.sides[i]
                self.titles[i].config(text=f"{WHO[i]}     LP {side.lp}     卡组 {side.deck}")
                for j, (zone, cards) in enumerate(zip(ZONES, side[2:])):
                    if j:
                        text.insert("end", "\n")
                    text.insert("end", f"{zone}   {len(cards)}", "zone" if cards else "empty")
                    if not cards:
                        continue
                    if j in (3, 4):
                        cards = cards[::-1]
                    lines = [render_card(j, c, name) for c in cards]
                    text.insert("end", "\n" + ("\n".join(lines) if j in (1, 2) else compact(lines)))
                text.yview_moveto(0)
                for word in self.query.get().split():
                    if word.isdecimal() and 5 <= len(word) <= 10:
                        word = names.get(int(word), word)
                    pos = "1.0"
                    while word and (pos := text.search(word, pos, "end", nocase=True)):
                        end = f"{pos}+{len(word)}c"
                        text.tag_add("hit", pos, end)
                        pos = end
                hit = text.tag_ranges("hit")
                if hit:
                    text.see(hit[0])
            text.config(state="disabled")
