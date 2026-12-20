import ctypes as C
import hashlib
import json
import os
import sqlite3
import struct
from pathlib import Path
from contextlib import closing
from prerelease import Prerelease

HERE = Path(__file__).resolve().parent
CARD = C.CFUNCTYPE(C.c_uint32, C.c_uint32, C.c_void_p)
SEND = C.CFUNCTYPE(None, C.c_int, C.c_void_p, C.c_int)
LOG = C.CFUNCTYPE(C.c_uint32, C.c_void_p, C.c_uint32)
EMPTY = bytes(80)


class Engine:
    def __init__(self, game, windbot):
        self.game = game
        self.windbot = windbot
        self.cards = {}
        self.names = {}
        self.details = {}
        self.effects = {}
        self.release = Prerelease(game / "Data/locales/zh-CN/cards.cdb", game / "expansions", HERE)
        with closing(sqlite3.connect(self.release.database.as_uri() + "?mode=ro", uri=True)) as db:
            fields = {row[1].lower() for row in db.execute("pragma table_info(texts)")}
            slots = [f"str{i}" if f"str{i}" in fields else "NULL" for i in range(1, 17)]
            for code, name, desc, *labels in db.execute("select id,name,desc," + ",".join(slots) + " from texts"):
                self.effects[code] = labels
                self.names[code] = name or str(code)
                self.details[code] = desc or ""
            for code, alias, sets, typ, atk, defense, level, race, attribute in db.execute(
                "select id,alias,setcode,type,atk,def,level,race,attribute from datas"
            ):
                self.names.setdefault(code, str(code))
                groups = [(sets >> i) & 65535 for i in (0, 16, 32, 48)]
                groups = [x for x in groups if x]
                if code in (8512558, 55088578):
                    groups = [0x8F, 0x54, 0x59, 0x82, 0x13A]
                rule = 0
                if code == 5405695 or (alias and not typ & 0x4000 and abs(code - alias) >= 20):
                    rule, alias = alias, 0
                link = defense if typ & 0x4000000 else 0
                self.cards[code] = [
                    code,
                    alias,
                    *groups,
                    *([0] * (16 - len(groups))),
                    typ,
                    level & 255,
                    attribute,
                    race,
                    atk,
                    0 if link else defense,
                    (level >> 24) & 255,
                    (level >> 16) & 255,
                    link,
                    rule,
                ]
        for row in self.cards.values():
            if row[1] in self.cards and not row[-1] and not row[18] & 0x4000:
                row[-1] = self.cards[row[1]][-1]
        self.tokens = {code for code, row in self.cards.items() if row[18] & 0x4000}
        self.extra = {code for code, row in self.cards.items() if row[18] & 0x4802040}
        self.cards = {
            code: struct.pack("<II16HIIIIiiIIII", *row) for code, row in self.cards.items()
        }
        changes = game / "Data/idChangelog.jsonp"
        self.official_ids = {}
        if changes.is_file():
            mapping = json.loads(changes.read_text(encoding="utf-8-sig"))
            self.official_ids = {int(k): v for k, v in mapping.items() if v in self.cards}
        self.lib = C.CDLL(str(HERE / "practice.dll"))
        ptr = C.c_void_p
        for name, args, result in [
            ("set_card_reader", [CARD], None),
            ("set_message_handler", [LOG], None),
            ("get_log_message", [ptr, ptr], None),
            ("create_duel_v2", [ptr], ptr),
            ("set_player_info", [ptr, C.c_int, C.c_int, C.c_int, C.c_int], None),
            ("new_card", [ptr, C.c_uint32, *([C.c_ubyte] * 5)], None),
            ("arena_begin", [], None),
            ("arena_end", [], None),
            ("arena_address", [], ptr),
            ("arena_used", [], C.c_size_t),
            ("route_state", [C.c_int], C.c_int),
            ("practice_insert", [C.c_uint32, C.c_int, C.c_int], C.c_int),
            ("practice_view", [C.c_int], C.c_int),
            ("practice_bind", [ptr, SEND], None),
            ("query_field_info", [ptr, ptr], C.c_int),
            ("query_field_card", [ptr, C.c_uint8, C.c_uint8, C.c_uint32, ptr, C.c_int], C.c_int),
            ("start_duel", [ptr, C.c_uint32], None),
            ("practice_pump", [], C.c_int),
            ("set_responseb", [ptr, ptr], None),
            ("end_duel", [ptr], None),
        ]:
            f = getattr(self.lib, name)
            f.argtypes = args
            f.restype = result
        self.card_cb = CARD(self.read)
        self.send_cb = SEND(lambda p, b, n: self.messages.append((p, C.string_at(b, n))))
        self.log_cb = LOG(self.log)
        self.release.bind(self.lib)
        self.lib.set_card_reader(self.card_cb)
        self.lib.set_message_handler(self.log_cb)
        self.duel = None

    def log(self, duel, typ):
        buf = C.create_string_buffer(4096)
        self.lib.get_log_message(duel, buf)
        with (HERE / "practice.log").open("a", encoding="utf8") as f:
            print(buf.value.decode("utf8", "replace"), file=f)
        return 0

    def read(self, code, data):
        C.memmove(data, self.cards.get(code, EMPTY), 80)
        return 0

    def start(self, setup):
        self.close()
        os.chdir(self.game)
        self.messages = []
        self.lib.arena_begin()
        self.duel = self.lib.create_duel_v2((C.c_uint32 * 8)(*setup["seed"]))
        for p, deck in enumerate(setup["decks"]):
            self.lib.set_player_info(self.duel, p, 8000, setup.get("initial_counts", [5, 5])[p], 1)
            for cards, location in zip(deck, (1, 64)):
                for code in cards:
                    self.lib.new_card(self.duel, code, p, p, location, 0, 8)
        self.lib.practice_bind(self.duel, self.send_cb)
        self.lib.start_duel(self.duel, 5 << 16)

    def pump(self):
        actor = self.lib.practice_pump()
        if actor not in (0, 1, 2):
            raise ValueError("决斗内核遇到无法解析的消息。")
        msgs, self.messages = self.messages, []
        digest = hashlib.sha256()
        for seat, body in msgs:
            digest.update(struct.pack("<BI", seat, len(body)) + body)
        return actor, msgs, digest.hexdigest()

    def answer(self, data):
        if not 1 <= len(data) <= 256:
            raise ValueError("无效的决斗选择。")
        self.lib.set_responseb(self.duel, data.ljust(256, b"\0"))

    def hand(self, seat):
        # QUERY_CODE alone reads the physical ID without touching the query cache.
        buf = C.create_string_buffer(65536)
        size = self.lib.query_field_card(self.duel, seat, 2, 1, buf, 0)
        if size < 0 or size % 12:
            raise ValueError("手牌数据长度异常。")
        return [code for length, flag, code in struct.iter_unpack("<III", buf.raw[:size])]

    def capture(self, previous=None):
        size = self.lib.arena_used()
        raw = C.string_at(self.lib.arena_address(), size)
        pages = []
        for off in range(0, size, 4096):
            page = raw[off : off + 4096]
            index = off // 4096
            if previous and index < len(previous[0]) and previous[0][index] == page:
                page = previous[0][index]
            pages.append(page)
        return pages, self.lib.route_state(-1)

    def restore(self, snapshot):
        pages, seat = snapshot
        image = b"".join(pages)
        C.memmove(self.lib.arena_address(), image, len(image))
        self.lib.route_state(seat)
        self.messages = []

    def view(self, human, snapshot):
        # Full field queries update the engine's incremental query cache.
        # Reinstall the checkpoint after collecting the display packets.
        try:
            turn = self.lib.practice_view(human)
            return turn, [b for seat, b in self.messages if seat == human]
        finally:
            self.restore(snapshot)

    def close(self):
        if self.duel:
            self.lib.end_duel(self.duel)
            self.lib.arena_end()
            self.duel = None
