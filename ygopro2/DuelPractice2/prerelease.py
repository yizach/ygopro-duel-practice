"""Read local YPK and loose expansions without writing to the game database."""
import ctypes as C
from contextlib import closing
import hashlib
from io import BytesIO
from pathlib import Path
import re
import sqlite3
import tempfile
import zlib
from zipfile import BadZipFile, ZipFile

SCRIPT = C.CFUNCTYPE(C.c_void_p, C.c_char_p, C.POINTER(C.c_int))
SUPER = "ygopro-super-pre.ypk"
MB = 1024**2
PACK_ERRORS = (BadZipFile, OSError, ValueError, RuntimeError, EOFError, zlib.error, sqlite3.Error)
CARD_SCRIPT = re.compile(r"script/c[0-9]+\.lua")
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
        fields = [c for c in columns if c.isidentifier() and (table == "datas" or c.lower() in available)]
        names = ",".join('"' + c + '"' for c in fields)
        # Some card editors omit optional numeric columns or leave them NULL.
        select = names
        if table == "datas":
            select = ",".join(f'coalesce("{c}",0)' if c.lower() in available else "0" for c in fields)
        rows = addon.execute(f"select {select} from {table}")
        params = ",".join("?" for _ in fields)
        db.executemany(f"insert or replace into {table} ({names}) values ({params})", rows)


def scan_pack(path):
    databases, scripts, pics = [], {}, {}
    total = 0
    official = path.name.casefold() == SUPER
    with ZipFile(path) as z:
        for item in z.infolist():
            name = item.filename.lower()
            if re.fullmatch(r"(?:cdb/)?[^/\\]+\.cdb", name):
                if item.file_size > 32 * MB:
                    raise ValueError("卡库超过 32 MB")
                databases.append((item.filename, item.CRC, item.file_size))
            elif re.fullmatch(r"pics/[0-9]{1,10}\.(jpg|png|webp)", name):
                pics[int(Path(name).stem)] = (path, item.filename)
            elif CARD_SCRIPT.fullmatch(name) or (official and LUA.fullmatch(name)):
                # A fan pack may supply card scripts, never replace the core libraries.
                total += item.file_size
                if item.file_size >= MB or total > 64 * MB:
                    raise ValueError("脚本大小超出限制")
                scripts[name.encode()] = C.create_string_buffer(z.read(item))
    return sorted(databases), scripts, pics


def merge_source(db, path, entries):
    if not entries:
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as addon:
            merge(db, addon)
        return
    with ZipFile(path) as z:
        for name, crc, size in entries:
            item = z.getinfo(name)
            if (item.CRC, item.file_size) != (crc, size):
                raise ValueError("卡包已改变，请重新打开练习面板")
            with closing(sqlite3.connect(":memory:")) as addon:
                addon.deserialize(z.read(item))
                merge(db, addon)


def cache_file(cache, base, sources):
    # Card authors often repack files in place with the same size and timestamp.
    identity = [("ypk-v2", base.name, base.stat().st_size, base.stat().st_mtime_ns)]
    for path, entries in sources.items():
        identity.append((path.name, entries or (path.stat().st_size, path.stat().st_mtime_ns)))
    tag = hashlib.sha256(repr(identity).encode()).hexdigest()[:24]
    return cache / f"{tag}.cdb"


class Prerelease:
    def __init__(self, base, expansions, home):
        self.folder = expansions
        self.buffers = {}
        self.pics = {}
        self.skipped = []
        self.database = base
        files = sorted((p for p in expansions.glob("*") if p.suffix.lower() in (".cdb", ".ypk")
                        and p.is_file()), key=lambda p: (p.name.casefold() != SUPER, p.name.casefold()))
        sources = {p: [] for p in files if p.suffix.lower() == ".cdb"}
        packs = {}
        for path in files:
            if path.suffix.lower() != ".ypk":
                continue
            try:
                entries, scripts, pics = scan_pack(path)
            except PACK_ERRORS as exc:
                self.skipped.append(f"{path.name}  {exc}")
                continue
            packs[path] = scripts, pics
            if entries:
                sources[path] = entries
        if sources:
            self.database = self.build_database(home / "card-cache", base, sources, packs)
        for scripts, pics in packs.values():
            self.buffers.update(scripts)
            self.pics.update(pics)

    def build_database(self, cache, base, sources, packs):
        # Loose databases first, then super-pre, then custom YPKs by filename.
        cache.mkdir(exist_ok=True)
        target = cache_file(cache, base, sources)
        if target.is_file():
            return target
        with tempfile.TemporaryDirectory(dir=cache) as tmp:
            path = Path(tmp) / "cards.cdb"
            with closing(sqlite3.connect(path)) as db:
                with closing(sqlite3.connect(base.as_uri() + "?mode=ro", uri=True)) as main:
                    main.backup(db)
                for source, entries in list(sources.items()):
                    try:
                        # Roll back the whole pack if even one database fails.
                        with db:
                            merge_source(db, source, entries)
                    except PACK_ERRORS as exc:
                        self.skipped.append(f"{source.name}  {exc}")
                        del sources[source]
                        packs.pop(source, None)
            if not sources:
                return base
            if self.skipped:
                target = cache_file(cache, base, sources)
            if not target.exists():
                path.replace(target)
            return target

    def image_sources(self, code, folders):
        if code in self.pics:
            path, name = self.pics[code]
            try:
                with ZipFile(path) as z:
                    pic = z.getinfo(name)
                    if pic.file_size <= 16 * MB:
                        yield BytesIO(z.read(pic))
            except (PACK_ERRORS + (KeyError,)):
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
        super().__init__(f"当前卡库缺少 {len(self.codes)} 种卡。请检查同人卡包或超先行卡包。")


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
    line("同人卡请向制卡作者获取对应的 .ypk 文件，超先行包不含这些卡。")
    line("超先行卡请下载或更新 ygopro-super-pre.ypk。")
    line("点「打开扩展目录」，放入所需的 .ypk，无需解压。")
    line(str(folder), foreground="#155d80")
    line("保存练习并关闭面板，重新打开后再选卡组。若仍缺卡，请核对卡号。")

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
