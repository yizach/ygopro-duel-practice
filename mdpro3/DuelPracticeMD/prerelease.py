"""Load MyCard's local super-pre package without unpacking it over the game."""
import ctypes as C
from contextlib import closing
import hashlib
from io import BytesIO
from pathlib import Path
import re
import sqlite3
import tempfile
from zipfile import BadZipFile, ZipFile

SCRIPT = C.CFUNCTYPE(C.c_void_p, C.c_char_p, C.POINTER(C.c_int))
CARD_DB = ("test-release.cdb", "test-update.cdb")
LUA = re.compile(r"script/(?:c[0-9]+|constant|procedure|utility)\.lua")


def merge(db, addon):
    addon.execute("PRAGMA trusted_schema=OFF")
    for table in ("datas", "texts"):
        columns = [row[1] for row in db.execute(f"pragma table_info({table})")]
        available = {row[1].lower() for row in addon.execute(f"pragma table_info({table})")}
        if not available:
            continue
        if "id" not in available:
            raise ValueError(f"扩展卡库 {table} 缺少卡号")
        fields = [c for c in columns if c.lower() in available and c.isidentifier()]
        names = ",".join('"' + c + '"' for c in fields)
        rows = addon.execute(f"select {names} from {table}")
        params = ",".join("?" for _ in fields)
        db.executemany(f"insert or replace into {table} ({names}) values ({params})", rows)


class Prerelease:
    def __init__(self, base, expansions, home):
        self.folder = expansions
        self.pack = expansions / "ygopro-super-pre.ypk"
        self.buffers = {}
        self.pics = {}
        self.database = base
        loose = sorted(expansions.glob("*.cdb"))
        sources = [base, *loose]
        if self.pack.is_file():
            sources.append(self.pack)
        if len(sources) == 1:
            return
        # The engine, hand picker and WindBot must all agree on the same IDs.
        identity = [(f.name, f.stat().st_size, f.stat().st_mtime_ns) for f in sources]
        tag = hashlib.sha256(repr(identity).encode()).hexdigest()[:24]
        cache = home / "card-cache"
        cache.mkdir(exist_ok=True)
        self.database = cache / f"{tag}.cdb"
        packed = []
        if self.pack.is_file():
            try:
                with ZipFile(self.pack) as z:
                    total = 0
                    for item in z.infolist():
                        name = item.filename
                        if re.fullmatch(r"pics/[0-9]+\.(jpg|png|webp)", name):
                            self.pics[int(Path(name).stem)] = name
                        elif LUA.fullmatch(name):
                            total += item.file_size
                            if item.file_size >= 1024**2 or total > 64 * 1024**2:
                                raise ValueError("超先行脚本大小异常")
                            self.buffers[name.encode()] = C.create_string_buffer(z.read(item))
                        elif name in CARD_DB and not self.database.exists():
                            if item.file_size > 32 * 1024**2:
                                raise ValueError("超先行卡库大小异常")
                            packed.append(z.read(item))
            except (BadZipFile, OSError) as exc:
                raise ValueError("无法读取 ygopro-super-pre.ypk，请确认超先行包已完整下载，再重新打开练习面板。") from exc
        if self.database.is_file():
            return
        with tempfile.TemporaryDirectory(dir=cache) as tmp:
            path = Path(tmp) / "cards.cdb"
            with closing(sqlite3.connect(path)) as db:
                with closing(sqlite3.connect(base.as_uri() + "?mode=ro", uri=True)) as main:
                    main.backup(db)
                with db:
                    for f in loose:
                        with closing(sqlite3.connect(f.as_uri() + "?mode=ro", uri=True)) as addon:
                            merge(db, addon)
                    # The packed release takes precedence over older loose copies.
                    for data in packed:
                        with closing(sqlite3.connect(":memory:")) as addon:
                            addon.deserialize(data)
                            merge(db, addon)
            if not self.database.exists():
                path.replace(self.database)

    def image_sources(self, code, folders):
        if code in self.pics:
            try:
                with ZipFile(self.pack) as z:
                    pic = z.getinfo(self.pics[code])
                    if pic.file_size <= 16 * 1024**2:
                        yield BytesIO(z.read(pic))
            except (BadZipFile, OSError, KeyError):
                pass
        for folder in folders:
            for ext in ("jpg", "png", "webp"):
                yield folder / f"{code}.{ext}"

    def bind(self, lib):
        default = lib.default_script_reader
        default.argtypes = SCRIPT._argtypes_
        default.restype = C.c_void_p

        def read(name, size):
            key = name.removeprefix(b"./")
            buf = self.buffers.get(key)
            if buf is None and LUA.fullmatch(key.decode("ascii", "replace")):
                try:
                    path = self.folder / key.decode("ascii")
                    if path.is_file() and path.stat().st_size < 1024**2:
                        buf = self.buffers[key] = C.create_string_buffer(path.read_bytes())
                except OSError:
                    pass
            if buf is None:
                return default(name, size)
            size[0] = C.sizeof(buf) - 1
            return C.addressof(buf)

        self.reader = SCRIPT(read)
        lib.set_script_reader.argtypes = [SCRIPT]
        lib.set_script_reader.restype = None
        lib.set_script_reader(self.reader)


DOWNLOAD = "https://cdn02.moecube.com:444/ygopro-super-pre/archive/ygopro-super-pre.ypk"
MIRROR = "https://cdn02.moecube.com/ygopro-super-pre/archive/ygopro-super-pre.ypk"


class MissingCards(ValueError):
    def __init__(self, codes):
        self.codes = sorted(set(codes))
        super().__init__(f"当前卡库缺少 {len(self.codes)} 种卡。请下载或更新超先行卡包。")


def show_missing(parent, game, title, error):
    import os
    import tkinter as tk
    from tkinter import messagebox, ttk
    import webbrowser

    folder = game / ("Expansions" if (game / "MDPro3.exe").is_file() else "expansions")
    win = tk.Toplevel(parent)
    win.title(title)
    win.transient(parent)
    win.resizable(False, False)
    box = ttk.Frame(win, padding=(20, 16))
    box.pack(fill="both", expand=True)
    width = max(460, int(420 * win.winfo_fpixels("1i") / 96))
    def line(text, **options):
        ttk.Label(box, text=text, wraplength=width, justify="left", **options).pack(anchor="w", pady=4)

    line(f"当前卡库缺少 {len(error.codes)} 种卡", font=("Microsoft YaHei UI", 13, "bold"))
    ids = "、".join(map(str, error.codes[:12]))
    line(ids + (" 等" if len(error.codes) > 12 else ""), foreground="#38536a")
    update = "已有超先行包，可能需要更新。" if (folder / "ygopro-super-pre.ypk").is_file() else "这些卡可能是尚未收录的先行卡。"
    line(update + "如果是新卡，请按下面的步骤操作。")
    line("1. 下载超先行包。若其他客户端已有新版，也可以直接复制。")
    line("2. 把 ygopro-super-pre.ypk 放入下方目录，保留原文件名，无需解压。")
    line(str(folder), foreground="#155d80")
    line("3. 保存当前练习，关闭并重新打开练习面板，再选择卡组。")
    line("若仍缺卡，请核对卡号，或确认卡组是否用了其他自定义扩展。", foreground="#555555")

    def open_folder():
        try:
            folder.mkdir(exist_ok=True)
            os.startfile(folder)
        except OSError as exc:
            messagebox.showerror("无法打开目录", str(exc), parent=win)

    def download(url):
        if not webbrowser.open(url):
            win.clipboard_clear()
            win.clipboard_append(url)
            messagebox.showinfo("下载地址已复制", "请将地址粘贴到浏览器打开。", parent=win)

    row = ttk.Frame(box)
    row.pack(fill="x", pady=(12, 0))
    for text, command in (("下载超先行包", lambda: download(DOWNLOAD)),
                          ("备用下载", lambda: download(MIRROR)),
                          ("打开扩展目录", open_folder), ("关闭", win.destroy)):
        ttk.Button(row, text=text, command=command).pack(side="left", padx=(0, 6), expand=True, fill="x")
    win.bind("<Escape>", lambda _: win.destroy())
    win.update_idletasks()
    win.geometry(f"+{max(0,(win.winfo_screenwidth()-win.winfo_reqwidth())//2)}"
                 f"+{max(0,(win.winfo_screenheight()-win.winfo_reqheight())//2)}")
    win.grab_set()
    win.focus_set()
    return win
