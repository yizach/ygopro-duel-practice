"""Exercise the Windows practice panel without sending keys to other apps."""
import importlib.util
from pathlib import Path
import sys
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[1]
CLIENTS = sorted(ROOT.glob("*/DuelPractice*/navigation.py"))


@unittest.skipUnless(sys.platform == "win32", "Windows practice shortcuts")
class NavigationTests(unittest.TestCase):
    def test_shortcuts(self):
        self.assertEqual(len(CLIENTS), 3)
        for path in CLIENTS:
            with self.subTest(client=path.parent.name):
                spec = importlib.util.spec_from_file_location("navigation", path)
                nav = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(nav)
                user = nav._user = Mock()
                user.GetAncestor.return_value = 100
                user.GetForegroundWindow.return_value = 100
                pressed = set()
                nav._down = pressed.__contains__
                nav.time = NS(monotonic=lambda: now)
                root = Mock()
                root.grab_current.return_value = root.focus_get.return_value = None
                proc = NS(pid=42, poll=lambda: None)
                session = NS(ready=True, saving=False, peers=[None, NS(proc=proc)])
                panel = NS(root=root, session=session, doc={"human": 1},
                           last=2, prev=Mock(), next=Mock())
                panel.prev.instate.return_value = panel.next.instate.return_value = False
                keys = nav.StepKeys()

                def poll(t, *codes):
                    nonlocal now
                    now = t
                    pressed.clear()
                    pressed.update(codes)
                    keys.poll(panel)

                now = 0
                poll(0, nav.LEFT)
                poll(0.1, nav.LEFT)
                panel.prev.invoke.assert_called_once()
                poll(0.5, nav.LEFT)
                poll(0.8)
                poll(0.9, nav.RIGHT)
                panel.next.invoke.assert_called_once()
                poll(1, nav.LEFT, nav.RIGHT)
                poll(2, nav.LEFT, 0x11)
                session.ready = False
                poll(3, nav.LEFT)
                session.ready = True
                session.saving = True
                poll(4, nav.LEFT)
                session.saving = False
                panel.prev.instate.return_value = True
                poll(5, nav.LEFT)
                panel.prev.instate.return_value = False
                root.focus_get.return_value = NS(winfo_toplevel=lambda: root,
                                                 winfo_class=lambda: "TSpinbox")
                poll(6, nav.LEFT)
                root.grab_current.return_value = object()
                poll(7, nav.LEFT)
                root.grab_current.return_value = None
                user.GetForegroundWindow.return_value = 200
                user.GetWindowThreadProcessId.side_effect = lambda h, p: setattr(p._obj, "value", 43)
                poll(8, nav.LEFT)
                self.assertEqual(panel.prev.invoke.call_count, 2)
                user.GetWindowThreadProcessId.side_effect = lambda h, p: setattr(p._obj, "value", 42)
                poll(9, nav.LEFT)
                self.assertEqual(panel.prev.invoke.call_count, 3)
                poll(10)
                poll(10.1, nav.RIGHT)
                self.assertEqual(panel.next.invoke.call_count, 2)
