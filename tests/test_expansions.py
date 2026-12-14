"""Cross-client expansion and cache tests. No installed game or network needed."""
from contextlib import closing
import ctypes as C
import importlib.util
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
CLIENTS = sorted(ROOT.glob("*/DuelPractice*/prerelease.py"))


def card(code, name):
    with closing(sqlite3.connect(":memory:")) as db:
        db.executescript("""
            create table datas(id integer primary key, type integer, alias integer, level integer);
            create table texts(id integer primary key, name text, desc text, str1 text);
        """)
        db.execute("insert into datas values(?,33,NULL,4)", (code,))
        db.execute("insert into texts values(?,?,?,?)", (code, name, "说明", "效果提示"))
        db.commit()
        return db.serialize()


class Expansions(unittest.TestCase):
    def setUp(self):
        self.assertEqual(len(CLIENTS), 3)
        self.assertEqual(len({p.read_bytes() for p in CLIENTS}), 1)
        spec = importlib.util.spec_from_file_location("addon", CLIENTS[0])
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.folder = root / "expansions"
        self.folder.mkdir()
        self.base = root / "cards.cdb"
        self.base.write_bytes(card(1, "基础"))
        self.load = lambda: module.Prerelease(self.base, self.folder, root)

    def pack(self, name, files):
        path = self.folder / name
        with ZipFile(path, "w") as archive:
            for key, value in files.items():
                archive.writestr(key, value)
        return path

    def names(self, release):
        with closing(sqlite3.connect(release.database)) as db:
            return dict(db.execute("select id,name from texts"))

    def test_independent_packs_and_loose_cards(self):
        before = self.base.read_bytes()
        (self.folder / "extra.cdb").write_bytes(card(2, "散装"))
        self.pack("ygopro-super-pre.ypk", {"test-release.cdb": card(3, "先行"),
                                           "script/procedure.lua": b"base", "pics/3.jpg": b"pre"})
        self.pack("我的卡.ypk", {"mine.cdb": card(4, "同人"), "script/c4.lua": b"effect",
                               "pics/4.jpg": b"fan", "script/procedure.lua": b"unrelated",
                               "../bad.cdb": card(9, "越界"), "../script/c1.lua": b"bad"})
        self.pack("addon.YPK", {"a.cdb": card(5, "甲"), "b.cdb": card(6, "乙")})
        for obj in (self.load(), self.load()):
            self.assertEqual(self.names(obj), {1: "基础", 2: "散装", 3: "先行", 4: "同人", 5: "甲", 6: "乙"})
            self.assertFalse(obj.skipped)
            self.assertEqual(obj.buffers[b"script/procedure.lua"].value, b"base")
            self.assertNotIn(b"script/c1.lua", obj.buffers)
            for code, expected in [(3, b"pre"), (4, b"fan")]:
                self.assertEqual(next(obj.image_sources(code, [])).read(), expected)
            with closing(sqlite3.connect(obj.database)) as db:
                self.assertEqual(db.execute("select alias from datas where id=4").fetchone(), (0,))
                self.assertEqual(db.execute("select str1 from texts where id=4").fetchone(), ("效果提示",))
        self.assertEqual(self.base.read_bytes(), before)

    def test_script_reader_and_loose_fallback(self):
        (self.folder / "script").mkdir()
        (self.folder / "script/c5.lua").write_bytes(b"loose")
        self.pack("lua.ypk", {"script/c4.lua": b"packed"})
        obj = self.load()
        self.assertEqual(obj.database, self.base)
        lib = Mock()
        obj.bind(lib)
        for code, expected in [(4, b"packed"), (5, b"loose")]:
            size = C.c_int()
            ptr = obj.reader(f"./script/c{code}.lua".encode(), C.byref(size))
            self.assertEqual(C.string_at(ptr, size.value), expected)
        lib.default_script_reader.assert_not_called()

    def test_update_with_same_timestamp_and_removal(self):
        path = self.pack("test.ypk", {"my.cdb": card(7, "甲")})
        stat = path.stat()
        one = self.load()
        self.pack(path.name, {"my.cdb": card(7, "乙")})
        os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))
        self.assertEqual(path.stat().st_size, stat.st_size)
        two = self.load()
        self.assertNotEqual(one.database, two.database)
        self.assertEqual(self.names(two)[7], "乙")
        path.unlink()
        self.assertEqual(self.load().database, self.base)

    def test_corrupt_pack_rolls_back_all_its_entries(self):
        self.pack("good.ypk", {"cards.cdb": card(4, "正常")})
        self.pack("broken.ypk", {"a.cdb": card(7, "残留"), "b.cdb": b"broken",
                                 "script/c7.lua": b"bad", "pics/7.jpg": b"bad"})
        (self.folder / "unfinished.ypk").write_bytes(b"not zip")
        obj = self.load()
        self.assertEqual(len(obj.skipped), 2)
        self.assertEqual(self.names(obj), {1: "基础", 4: "正常"})
        self.assertNotIn(b"script/c7.lua", obj.buffers)
        self.assertNotIn(7, obj.pics)
