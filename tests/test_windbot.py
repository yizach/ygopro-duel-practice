"""Exercise both portable clients without installing a game or showing Tk."""
import importlib.util
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[1]
FILES = [ROOT / p / "windbot.py" for p in ("ygopro2/DuelPractice2", "mdpro3/DuelPracticeMD")]
spec = importlib.util.spec_from_file_location("windbot", FILES[0])
wb = importlib.util.module_from_spec(spec)
spec.loader.exec_module(wb)


def install(root):
    bot = root / "WindBot"
    for file in ("WindBot.exe", "x64/sqlite3.dll", "Decks/AI_Burn.ydk"):
        path = bot / file
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
    (root / "bot.conf").write_text("!对手\nName=A Deck='Burn'\n!坏行\n", encoding="utf-8-sig")
    return bot


class WindBotTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.game = self.base / "Games/ygopro2"
        self.game.mkdir(parents=True)
        self.sibling = self.game.parent / "ygopro"
        self.settings = self.game / "windbot-path.txt"

    def find(self, choose=None):
        return wb.locate(self.game, self.settings, choose or self.fail)

    def test_clients_match(self):
        self.assertEqual(FILES[0].read_bytes(), FILES[1].read_bytes())

    def test_original_sibling_first(self):
        install(self.game)
        bot = install(self.sibling)
        self.assertEqual(self.find(), (bot, {"对手": "Burn"}))

    def test_portable_fallback(self):
        local = install(self.game)
        sibling = install(self.sibling)
        (sibling / "x64/sqlite3.dll").unlink()
        self.assertEqual(self.find()[0], local)
        (self.game / "bot.conf").unlink()
        cancel = Mock(return_value=None)
        self.assertIsNone(self.find(cancel))
        self.assertIn("bot.conf", cancel.call_args.args[0])
        self.assertIn("sqlite3.dll", cancel.call_args.args[0])

    def test_browse_retry_remember_move(self):
        bot = install(self.base / "其他位置/ygopro")
        choose = Mock(side_effect=[self.game, bot])
        self.assertEqual(self.find(choose)[0], bot)
        self.assertEqual(choose.call_count, 2)
        local = install(self.game)
        self.assertEqual(self.find()[0], bot)
        bot.rename(bot.with_name("old"))
        self.assertEqual(self.find()[0], local)

    def test_bad_config_and_empty_decks(self):
        local = install(self.game)
        (self.game / "bot.conf").write_text("!broken\n", encoding="utf8")
        with self.assertRaisesRegex(ValueError, "bot.conf"):
            wb.inspect_install(self.game)
        (local / "Decks/AI_Burn.ydk").unlink()
        with self.assertRaisesRegex(ValueError, "Decks"):
            wb.inspect_install(self.game)

    @unittest.skipUnless(os.name == "nt", "Windows directories")
    def test_retarget_stale_junction_without_touching_real_files(self):
        bot = install(self.sibling)
        target = self.game / "x64"
        wb.prepare_bot(bot, self.game)
        wb.prepare_bot(bot, self.game)
        self.assertTrue(target.samefile(bot / "x64"))
        local = install(self.game)
        wb.prepare_bot(local, self.game)
        self.assertTrue((bot / "x64/sqlite3.dll").is_file())
        local.rename(self.game / "moved")
        wb.prepare_bot(bot, self.game)
        self.assertTrue(target.samefile(bot / "x64"))
        target.rmdir()
        target.mkdir()
        marker = target / "keep.txt"
        marker.touch()
        with self.assertRaises(FileExistsError):
            wb.prepare_bot(bot, self.game)
        self.assertTrue(marker.exists())
