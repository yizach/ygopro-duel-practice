import json
import tkinter as tk
from collections import Counter
from tkinter import ttk
from engine import HERE
from session import player_deck

try:
    from PIL import Image, ImageTk
except ImportError:
    Image = ImageTk = None


def bot_deck(bot, engine):
    files = json.loads((HERE / "botdecks.json").read_text(encoding="utf-8-sig"))
    path = engine.game.parent / "ygopro/WindBot/Decks" / (files[bot] + ".ydk")
    if not path.is_file():
        raise ValueError(f"当前 WindBot 没有安装 {path.name}，请选择其他 AI。")
    return player_deck(path, engine)


class HandPicker(tk.Toplevel):
    def __init__(self, parent, engine, side, main, chosen, commit, exact=False, total=5):
        super().__init__(parent)
        self.title(f"选择{side}起手 · {len(main)} 张主卡")
        self.transient(parent)
        self.engine = engine
        self.counts = Counter(main)
        self.selected = list(chosen)
        self.commit = commit
        self.exact = tk.BooleanVar(value=exact)
        self.photos = {}
        self.current = None
        self.page = 0
        self.cols = 6 if self.winfo_screenwidth() >= 950 else 5
        self.rows = 3 if self.winfo_screenheight() >= 780 else 2
        self.size = self.cols * self.rows
        frame = ttk.Frame(self, padding=14)
        frame.pack()
        left = ttk.Frame(frame)
        left.grid(row=0, column=0, sticky="nw")
        bar = ttk.Frame(left)
        bar.pack(fill="x", pady=(0, 8))
        ttk.Label(bar, text="检索主卡组", font=("Microsoft YaHei UI", 11, "bold")).pack(side="left")
        self.search = tk.StringVar()
        self.entry = ttk.Entry(bar, textvariable=self.search, width=24)
        self.entry.pack(side="left", padx=9)
        ttk.Button(bar, text="清空", width=5, command=lambda: self.search.set("")).pack(side="left")
        ttk.Label(bar, text="  卡名 / 卡号").pack(side="left")
        self.gridbox = ttk.Frame(left)
        self.gridbox.pack()
        self.tiles = []
        for i in range(self.size):
            cell = tk.Frame(
                self.gridbox,
                width=104,
                height=131,
                bg="#eef1f5",
                highlightthickness=1,
                highlightbackground="#d3dae3",
            )
            cell.grid(row=i // self.cols, column=i % self.cols, padx=2, pady=2)
            cell.grid_propagate(False)
            art = tk.Label(cell, bg="#eef1f5", cursor="hand2", wraplength=92)
            art.place(x=0, y=1, width=102, height=91)
            title = tk.Label(
                cell, bg="#eef1f5", font=("Microsoft YaHei UI", 9), wraplength=101, cursor="hand2"
            )
            title.place(x=0, y=92, width=102, height=35)
            qty = tk.Label(cell, bg="#214766", fg="white", font=("Segoe UI", 9, "bold"), padx=4)
            qty.place(x=101, y=1, anchor="ne")
            for widget in (cell, art, title, qty):
                widget.bind("<Enter>", lambda ev, i=i: self.preview(i))
                widget.bind("<Button-1>", lambda ev, i=i: self.pick(i))
                widget.bind("<Button-3>", lambda ev, i=i: self.undo(i))
            self.tiles.append((cell, art, title, qty))
        nav = ttk.Frame(left)
        nav.pack(fill="x", pady=(6, 0))
        self.back = ttk.Button(nav, text="上一页", command=lambda: self.move(-1))
        self.back.pack(side="left")
        self.forward = ttk.Button(nav, text="下一页", command=lambda: self.move(1))
        self.forward.pack(side="right")
        self.info = ttk.Label(nav, anchor="center")
        self.info.pack(fill="x", expand=True)
        sidebox = ttk.Frame(frame, width=214, height=70 + 135 * self.rows)
        sidebox.grid(row=0, column=1, sticky="ns", padx=(15, 0))
        sidebox.pack_propagate(False)
        self.big = tk.Label(sidebox, bg="#e7edf3", fg="#33465b", wraplength=185)
        self.big.pack(fill="x", ipady=3)
        self.name = ttk.Label(sidebox, wraplength=212, font=("Microsoft YaHei UI", 10, "bold"))
        self.name.pack(anchor="w", pady=(6, 3))
        self.desc = tk.Text(
            sidebox,
            width=22,
            wrap="char",
            relief="flat",
            bg="#f0f0f0",
            font=("Microsoft YaHei UI", 9),
        )
        scroll = ttk.Scrollbar(sidebox, command=self.desc.yview)
        self.desc.config(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.desc.pack(fill="both", expand=True)
        ttk.Separator(frame).grid(row=1, column=0, columnspan=2, sticky="ew", pady=9)
        bottom = ttk.Frame(frame)
        bottom.grid(row=2, column=0, columnspan=2, sticky="ew")
        self.slots = []
        for i in range(5):
            slot = tk.Label(
                bottom,
                bg="#e1e8f1",
                fg="#3e576d",
                wraplength=87,
                cursor="hand2",
                font=("Microsoft YaHei UI", 9),
            )
            slot.grid(row=0, column=i, padx=3, sticky="nsew")
            bottom.columnconfigure(i, minsize=89)
            slot.bind("<Button-1>", lambda e, i=i: self.remove(i))
            slot.bind(
                "<Enter>",
                lambda e, i=i: self.detail(self.selected[i]) if i < len(self.selected) else None,
            )
            self.slots.append(slot)
        bottom.rowconfigure(0, minsize=88)
        actions = ttk.Frame(bottom)
        actions.grid(row=0, column=5, padx=(14, 0), sticky="ew")
        bottom.columnconfigure(5, weight=1)
        row = ttk.Frame(actions)
        row.pack(anchor="w")
        ttk.Label(row, text="起手", font=("Microsoft YaHei UI", 10, "bold")).pack(side="left")
        self.total = ttk.Combobox(row, width=3, state="readonly", values=(1, 2, 3, 4, 5))
        self.total.set(total)
        self.total.pack(side="left", padx=4)
        self.total.bind("<<ComboboxSelected>>", lambda _: self.render())
        self.count = ttk.Label(row, font=("Microsoft YaHei UI", 9))
        self.count.pack(side="left")
        self.only = ttk.Checkbutton(
            actions, text="只抽已选，不随机补齐", variable=self.exact, command=self.render
        )
        self.only.pack(anchor="w", pady=(3, 6))
        for name, fn in (("全随机", self.clear), ("取消", self.destroy), ("确定", self.finish)):
            ttk.Button(actions, text=name, width=7, command=fn).pack(side="left", padx=(0, 5))
        self.search.trace_add("write", self.filter)
        self.bind("<Escape>", lambda ev: self.destroy())
        self.bind(
            "<MouseWheel>",
            lambda ev: self.move(-1 if ev.delta > 0 else 1) if ev.widget is not self.desc else None,
        )
        self.entry.bind("<Return>", lambda ev: self.pick(0))
        self.filter()
        self.update_idletasks()
        self.geometry(
            f"+{max(0, (self.winfo_screenwidth() - self.winfo_reqwidth()) // 2)}+{max(0, (self.winfo_screenheight() - self.winfo_reqheight()) // 2 - 22)}"
        )
        self.grab_set()
        self.entry.focus_set()

    def photo(self, c, h):
        key = (c, h)
        if key not in self.photos:
            result = None
            if Image:
                folders = [self.engine.game / name for name in ('expansions/pics', 'Picture/Art', 'Picture/Art2')]
                for source in self.engine.release.image_sources(c, folders):
                    try:
                        with Image.open(source) as img:
                            img.thumbnail((int(h * 0.73), h), Image.Resampling.LANCZOS)
                            result = ImageTk.PhotoImage(img, master=self)
                        break
                    except OSError:
                        pass
            self.photos[key] = result
        return self.photos[key] or ""

    def filter(self, *_):
        q = self.search.get().strip().casefold().replace(" ", "").replace("皮纳", "皮呐")
        self.matches = [
            c
            for c in self.counts
            if q in self.engine.names[c].casefold().replace(" ", "").replace("皮纳", "皮呐") or q in f"{c:08d}"
        ]
        self.page = 0
        self.render()
        self.preview(0)

    def move(self, d):
        if 0 <= self.page + d < self.pages:
            self.page += d
            self.render()
            self.preview(0)

    def render(self):
        self.pages = max(1, (len(self.matches) + self.size - 1) // self.size)
        self.visible = self.matches[self.page * self.size : (self.page + 1) * self.size]
        self.info.config(
            text=f"共 {len(self.matches)} 种   ·   第 {self.page + 1} / {self.pages} 页"
        )
        self.back.config(state="normal" if self.page else "disabled")
        self.forward.config(state="normal" if self.page + 1 < self.pages else "disabled")
        chosen = len(self.selected)
        self.total.configure(values=list(range(max(1, chosen), 6)))
        if self.exact.get():
            self.total.configure(state="disabled")
            if self.total.winfo_manager():
                self.total.pack_forget()
            self.count.config(text=f" {chosen} 张 · 仅限已选")
            total = chosen
        else:
            if not self.total.winfo_manager():
                self.total.pack(side="left", padx=4, before=self.count)
            self.total.configure(state="readonly")
            total = max(chosen, int(self.total.get()))
            self.total.set(total)
            self.count.config(text=f"张 · 已选 {chosen}，随机 {total - chosen}")
        for i, (cell, art, title, qty) in enumerate(self.tiles):
            c = self.visible[i] if i < len(self.visible) else None
            n = self.counts[c] - self.selected.count(c)
            art.config(image=self.photo(c, 89) if c else "", text=str(c) if c else "")
            name = self.engine.names[c] if c else ""
            title.config(
                text=name if len(name) <= 15 else name[:14] + "…", fg="#142a42" if n else "#8792a1"
            )
            qty.config(
                text=f"×{n}" if c else "", bg=("#214766" if n else "#9da9b6") if c else "#eef1f5"
            )
            cell.config(highlightbackground="#198969" if c in self.selected else "#d3dae3")
        for i, slot in enumerate(self.slots):
            c = self.selected[i] if i < len(self.selected) else None
            slot.config(
                image=self.photo(c, 82) if c else "",
                text=self.engine.names[c][:12] if c else ("空位" if i >= total else "随机"),
            )

    def preview(self, i):
        if i < len(self.visible):
            self.detail(self.visible[i])
        elif not self.visible:
            self.detail(None)

    def detail(self, c):
        if c == self.current:
            return
        self.current = c
        self.big.config(
            image=self.photo(c, 228 if self.rows == 3 else 157) if c else "",
            text=str(c) if c else "没有匹配的卡片",
        )
        self.name.config(text=self.engine.names[c] if c else "")
        self.desc.config(state="normal")
        self.desc.delete("1.0", "end")
        if c:
            self.desc.insert("end", f"{c:08d}\n" + self.engine.details[c])
        self.desc.config(state="disabled")

    def pick(self, i):
        if i >= len(self.visible):
            return
        c = self.visible[i]
        if len(self.selected) >= 5 or self.selected.count(c) >= self.counts[c]:
            self.count.config(text="已选满 5 张" if len(self.selected) >= 5 else "这张卡已全部选中")
            return
        if not self.exact.get() and len(self.selected) >= int(self.total.get()):
            self.count.config(text="张已选满，可调大张数")
            return
        self.selected.append(c)
        self.render()

    def undo(self, i):
        if i < len(self.visible) and self.visible[i] in self.selected:
            self.remove(self.selected.index(self.visible[i]))

    def remove(self, i):
        if i < len(self.selected):
            self.selected.pop(i)
            self.render()

    def clear(self):
        self.total.set(5)
        self.exact.set(False)
        self.selected.clear()
        self.render()

    def finish(self):
        self.commit(
            self.selected.copy(), self.exact.get(), max(len(self.selected), int(self.total.get()))
        )
        self.destroy()

class AddCard(tk.Toplevel):
    """Search the installed card pool, independently of both starting decks."""
    photo = HandPicker.photo

    def __init__(self, panel):
        super().__init__(panel.root)
        self.panel, self.engine = panel, panel.engine
        self.session, self.step = panel.session, panel.last
        self.photos = {}
        self.title("临时加卡 · 第 %d 步" % self.step)
        self.transient(panel.root)
        self.resizable(False, False)
        box = ttk.Frame(self, padding=14)
        box.pack()
        left = ttk.Frame(box)
        left.grid(row=0, column=0, sticky="ns")
        ttk.Label(left, text="搜索全部卡片", font=("Microsoft YaHei UI", 11, "bold")).pack(anchor="w")
        search = ttk.Frame(left)
        search.pack(fill="x", pady=7)
        self.query = tk.StringVar()
        entry = ttk.Entry(search, textvariable=self.query, width=26)
        entry.pack(side="left", fill="x", expand=True)
        ttk.Button(search, text="清空", width=5, command=lambda: self.query.set("")).pack(side="left", padx=(6, 0))
        self.found = ttk.Label(left)
        self.found.pack(anchor="w", pady=(0, 5))
        results = ttk.Frame(left)
        results.pack(fill="both", expand=True)
        self.listing = tk.Listbox(results, width=39, height=13, exportselection=False,
                                  activestyle="none", font=("Microsoft YaHei UI", 10))
        scroll = ttk.Scrollbar(results, command=self.listing.yview)
        scroll.pack(side="right", fill="y")
        self.listing.configure(yscrollcommand=scroll.set)
        self.listing.pack(fill="both", expand=True)
        self.listing.bind("<<ListboxSelect>>", self.show)
        right = ttk.Frame(box, width=260, height=370)
        right.grid(row=0, column=1, padx=(14, 0), sticky="ns")
        right.pack_propagate(False)
        self.art = tk.Label(right, bg="#eef1f5", fg="#456078")
        self.art.pack(fill="x")
        self.name = ttk.Label(right, wraplength=258, font=("Microsoft YaHei UI", 10, "bold"))
        self.name.pack(anchor="w", pady=5)
        self.text = tk.Text(right, wrap="char", relief="flat", width=27, height=6)
        self.text.pack(fill="both", expand=True)
        bar = ttk.Frame(box)
        bar.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(13, 7))
        self.side = ttk.Combobox(bar, values=["我方", "对手"], width=6, state="readonly")
        self.side.current(0)
        self.side.pack(side="left")
        self.buttons = {}
        for zone, title in [(2, "加入手牌"), (1, "放到主卡组顶"), (64, "加入额外卡组")]:
            btn = ttk.Button(bar, text=title, command=lambda loc=zone: self.commit(loc))
            btn.pack(side="left", fill="x", expand=True, padx=(7, 0))
            self.buttons[zone] = btn
        self.tip = ttk.Label(box, foreground="#215b80")
        self.tip.grid(row=2, column=0, columnspan=2, sticky="w")
        def normalize(s):
            return s.casefold().replace(" ", "").replace("皮纳", "皮呐")

        self.pool = [(c, normalize(self.engine.names[c]), f"{c:08d}")
                     for c in self.engine.cards if c not in self.engine.tokens and c > 0]

        def filter_cards(*_):
            q = normalize(self.query.get().strip())
            self.matches = [c for c, name, number in self.pool if q in name or q in number]
            if q:
                self.matches.sort(key=lambda c: (q not in (str(c), f"{c:08d}", normalize(self.engine.names[c])),
                                                  len(self.engine.names[c])))
            self.found.configure(text=f"卡名或卡号 · {len(self.matches)} 张" if q else "输入卡名或卡号，如「死者苏生」")
            self.listing.delete(0, "end")
            if self.matches:
                self.listing.insert("end", *(f"{c:08d}   {self.engine.names[c]}" for c in self.matches))
                self.listing.selection_set(0)
                self.listing.yview_moveto(0)
            self.show()

        self.query.trace_add("write", filter_cards)
        self.bind("<Escape>", lambda _: self.destroy())
        entry.bind("<Down>", lambda _: self.listing.focus_set())
        filter_cards()
        self.update_idletasks()
        self.geometry(f"+{max(0,(self.winfo_screenwidth()-self.winfo_reqwidth())//2)}"
                      f"+{max(0,(self.winfo_screenheight()-self.winfo_reqheight())//2)}")
        self.grab_set()
        entry.focus_set()

    def show(self, *_):
        idx = self.listing.curselection()
        code = self.matches[idx[0]] if idx else None
        self.code = code
        photo = self.photo(code, 193) if code else ""
        self.art.config(image=photo, text="暂无卡图" if code and not photo else "")
        self.name.config(text=self.engine.names[code] if code else "没有匹配的卡片")
        self.text.config(state="normal")
        self.text.delete("1.0", "end")
        self.text.insert("end", self.engine.details.get(code, ""))
        self.text.config(state="disabled")
        for zone, btn in self.buttons.items():
            ok = code and (zone == 64) == (code in self.engine.extra)
            btn.configure(state="normal" if ok else "disabled")
        self.tip.config(text="仅修改本局，← 可撤回。加卡会替换当前步骤之后的路线。"
                        if self.step < len(self.session.doc["points"]) - 1
                        else "仅修改本局，← 可撤回。不会触发抽卡或检索效果，也不会修改原卡组。")

    def commit(self, zone):
        p = self.panel
        if (not self.code or self.session is not p.session or self.step != p.last
                or not self.session.ready or self.session.live_actor not in (0, 1)):
            self.tip.config(text="局面已经改变，请关闭窗口后重新选择。")
            return
        side = self.side.current()
        state = self.session.boards[self.step].sides[side]
        if {1: state.deck, 2: len(state.hand), 64: len(state.extra)}[zone] >= 100:
            self.tip.config(text="该区域已达到练习上限 100 张。")
            return
        edit = [self.session.doc["human"] ^ side, zone, self.code]
        self.destroy()
        p.goto(self.step, auto=not self.session.paused, preview=p.previewing(), edit=edit)
