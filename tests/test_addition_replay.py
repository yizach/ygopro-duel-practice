"""Check the actual YRP3D bytes without requiring Unity."""
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
import struct
import unittest

ROOT = Path(__file__).resolve().parents[1]


def recorders():
    for path in ("ygopro2/DuelPractice2", "mdpro3/DuelPracticeMD"):
        spec = spec_from_file_location("recording", ROOT / path / "recording.py")
        module = module_from_spec(spec)
        spec.loader.exec_module(module)
        yield path, module


def move(code, player, zone, seq):
    return struct.pack("<BII4BI", 50, code, 0, player, zone, seq, 8, 0)


class AdditionReplayTests(unittest.TestCase):
    def test_immediate_update_even_for_last_card(self):
        for client, recorder in recorders():
            for zone in (2, 64):
                for seq in (0, 1, 14):
                    with self.subTest(client=client, zone=zone, seq=seq):
                        msg = move(83764718, 1, zone, seq)
                        block = recorder.addition_frame(msg)
                        self.assertEqual(block[:21], recorder.frame(msg))
                        self.assertEqual(struct.unpack_from("<BI2B", block, 21),
                                         (6, 18 + 4 * seq, 1, zone))
                        self.assertEqual(block[28:-16], struct.pack("<I", 4) * seq)
                        self.assertEqual(struct.unpack("<III4B", block[-16:]),
                                         (16, 3, 83764718, 1, zone, seq, 8))

    def test_hidden_opponent_code_remains_zero(self):
        for client, recorder in recorders():
            with self.subTest(client=client):
                block = recorder.addition_frame(move(0, 0, 2, 3))
                self.assertEqual(struct.unpack("<III4B", block[-16:]),
                                 (16, 3, 0, 0, 2, 3, 8))

    def test_deck_move_needs_no_hand_update(self):
        for client, recorder in recorders():
            with self.subTest(client=client):
                msg = move(55144522, 0, 1, 38)
                self.assertEqual(recorder.addition_frame(msg), recorder.frame(msg))
