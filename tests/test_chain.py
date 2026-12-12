"""Run with python -m unittest discover -s tests. No game installation needed."""

import importlib.util
from pathlib import Path
import struct
from types import SimpleNamespace
import unittest

ROOT = Path(__file__).resolve().parents[1]
CLIENTS = [ROOT / "ygopro/DuelPractice", ROOT / "ygopro2/DuelPractice2", ROOT / "mdpro3/DuelPracticeMD"]


def load(path):
    spec = importlib.util.spec_from_file_location(path.parent.name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class ChainTests(unittest.TestCase):
    def test_current_position_and_activation_zone(self):
        # A hand trap has already moved to the graveyard to pay its cost.
        link = struct.pack("<I7BI", 14558127, 1, 16, 0, 1, 1, 2, 3, 0)
        field = bytes([162, 5]) + bytes(50) + bytes([1]) + link
        for client in CLIENTS:
            with self.subTest(client=client):
                b = load(client / "board.py")
                mirror = load(client / "perspective.py").mirror
                self.assertEqual(b.field_links(field), (link,))
                self.assertEqual(b.field_links(mirror(field))[0][4:10], bytes([0, 16, 0, 1, 0, 2]))
                self.assertEqual(mirror(mirror(field)), field)
                with self.assertRaises(ValueError):
                    b.field_links(field[:-1])
                board = b.Board(4, (), ((1, 14558127),), (link,))
                engine = SimpleNamespace(names={14558127: "灰流丽"}, effects={})
                self.assertIn("C1 对手 · 灰流丽（手牌）", b.chain_text(board, engine))

    def test_resolution_and_next_chain(self):
        for client in CLIENTS:
            with self.subTest(client=client):
                b = load(client / "board.py")
                first = bytes([70]) + bytes(15) + bytes([1])
                cost = b.ChainState().advance(first)
                self.assertEqual(cost.pending, 1)
                confirmed = cost.advance(bytes([71, 1]))
                self.assertFalse(confirmed.pending)
                solving = confirmed.advance(bytes([72, 2]))
                self.assertEqual(solving.solving, 2)
                solved = solving.advance(bytes([73, 2]))
                self.assertEqual(b.active_links((1, 2), solved), (1,))
                self.assertEqual(b.active_links((1,), solved), (1,))
                new = solved.advance(bytes([74])).advance(first)
                self.assertEqual(new.serial, 2)
                self.assertFalse(new.solving)

    def test_special_count_is_not_the_forced_flag(self):
        for client in CLIENTS:
            with self.subTest(client=client):
                b = load(client / "board.py")
                board = b.Board(4, (), ())
                engine = SimpleNamespace(names={1001: "候选卡"}, effects={1001: ["检索", "抽卡"]})
                option = struct.pack("<BBIII", 0, 0, 1001, 2 << 8, 1001 << 4)
                prompt = bytes([16, 1, 1, 1]) + bytes(8) + option
                title, label = b.decision(board, engine, prompt, "")
                self.assertEqual(title, "可发动")
                self.assertIn("检索", label)
                self.assertFalse(b.decision(board, engine, prompt, "", show=False)[1])
                prompt = bytes([16, 1, 2, 0]) + bytes(8) + option + struct.pack(
                    "<BBIII", 0, 1, 1001, 2 << 8, (1001 << 4) + 1)
                title, label = b.decision(board, engine, prompt, "")
                self.assertEqual(title, "选择必发效果")
                self.assertIn("抽卡", label)
                self.assertIn("检索", label)
                self.assertFalse(board.chain)
