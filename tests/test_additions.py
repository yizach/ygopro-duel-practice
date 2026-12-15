"""Exercise addition checkpoints and portable saves without a running client."""
import importlib.util
from pathlib import Path
from types import SimpleNamespace as NS
import sys
import unittest
from unittest.mock import AsyncMock, Mock, patch

ROOT = Path(__file__).resolve().parents[1]
CLIENTS = sorted(ROOT.glob("*/DuelPractice*/additions.py"))


class AdditionTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.assertEqual(len(CLIENTS), 3)
        self.assertEqual(len({p.read_bytes() for p in CLIENTS}), 1)
        spec = importlib.util.spec_from_file_location("additions", CLIENTS[0])
        self.add = importlib.util.module_from_spec(spec)
        self.board = NS(phase=4, state=None)
        with patch.dict(sys.modules, {"board": NS(describe=Mock(return_value=self.board)),
                                     "prerelease": NS(MissingCards=ValueError)}):
            spec.loader.exec_module(self.add)
        self.engine = Mock(cards={1, 2, 3}, tokens={3}, extra={2}, names={1: "普通", 2: "融合"})
        self.engine.lib.practice_insert.return_value = 256
        self.engine.pump.return_value = (1, [(1, b"\x0bnew")], "unused")
        self.doc = dict(human=1, points=[[0, "a" * 64]], actions=[])
        self.session = NS(engine=self.engine, doc=self.doc, trim=Mock(), bot_sync=AsyncMock(),
                          peers=[Mock(), Mock()], boards={0: self.board},
                          snapshots={0: ("before", 1, b"\x0bold", "a" * 64, (), (), ())})

    def test_zone_and_id_validation(self):
        for edit in ([0, 2, 1], [1, 1, 1], [1, 64, 2]):
            self.add.validate_edit(self.engine, edit)
        for edit in ([0, 2, 2], [0, 64, 1], [0, 1, 3], [1, 4, 1],
                     [0, 1, 404], [2, 2, 1], [False, 2, 1], [0, 2]):
            with self.subTest(edit=edit), self.assertRaises(ValueError):
                self.add.validate_edit(self.engine, edit)

    async def test_refresh_and_rebuild(self):
        s = self.session
        edit = [1, 2, 1]
        self.assertEqual(await self.add.insert(s, 0, edit), 1)
        self.assertEqual(s.snapshots[0][2], b"\x0bold")
        self.assertEqual(s.snapshots[1][2], b"\x0bnew")
        self.assertIn("我方手牌", self.add.label(s, 1))
        self.assertEqual(s.peers[0].send.call_args.args[1][1:5], bytes(4))
        s.bot_sync.assert_awaited_once_with(112, 1)
        self.assertEqual(await self.add.insert(s, 0, edit, loading=True), 1)
        s.trim.assert_called_once_with(0)
        self.assertEqual(len(self.doc["actions"]), 1)
        self.doc["points"][1][1] = "b" * 64
        with self.assertRaises(ValueError):
            await self.add.insert(s, 0, edit, loading=True)

    async def test_fixed_selection_and_bot_visibility(self):
        s = self.session
        s.engine.lib.practice_insert.return_value = 5
        await self.add.insert(s, 0, [0, 64, 2])
        s.engine.pump.assert_not_called()
        self.assertEqual(s.snapshots[1][2], s.snapshots[0][2])
        self.assertIn("对手额外卡组", self.add.label(s, 1))
        self.assertEqual(s.peers[0].send.call_args.args[1][1:5], bytes([2, 0, 0, 0]))

    async def test_rejection_preserves_route(self):
        s = self.session
        s.engine.lib.practice_insert.return_value = -1
        with self.assertRaises(self.add.CannotInsert):
            await self.add.insert(s, 0, [1, 1, 1])
        s.engine.restore.assert_called_once_with("before")
        s.trim.assert_not_called()
        self.assertEqual(len(self.doc["points"]), 1)
        self.assertEqual(self.doc["actions"], [])
