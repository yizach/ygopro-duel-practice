"""Left/right shortcuts scoped to this practice panel and its local table."""
import ctypes as C
import time
import tkinter as tk
from ctypes import wintypes as W

_user = C.WinDLL("user32")
_user.GetForegroundWindow.restype = W.HWND
_user.GetAncestor.argtypes = (W.HWND, W.UINT)
_user.GetAncestor.restype = W.HWND
_user.GetWindowThreadProcessId.argtypes = (W.HWND, C.POINTER(W.DWORD))
_user.GetAsyncKeyState.restype = C.c_short
LEFT, RIGHT = 0x25, 0x27
MODIFIERS = (0x10, 0x11, 0x12, 0x5B, 0x5C)  # Shift, Ctrl, Alt, Win


def _down(key):
    return _user.GetAsyncKeyState(key) < 0


def _focused(panel):
    hwnd = _user.GetForegroundWindow()
    if not hwnd:
        return False
    root = panel.root
    try:
        if root.grab_current() is not None:
            return False
        if hwnd == _user.GetAncestor(root.winfo_id(), 2):  # GA_ROOT
            focus = root.focus_get()
            return focus is None or (
                focus.winfo_toplevel() == root
                and focus.winfo_class() not in (
                    "Entry", "TEntry", "Spinbox", "TSpinbox", "TCombobox", "Text"
                )
            )
    except (tk.TclError, KeyError):
        return False
    peer = panel.session.peers[panel.doc["human"]]
    if not peer.proc or getattr(peer, "parked", False) or getattr(panel.session, "ended", False):
        return False
    pid = W.DWORD()
    _user.GetWindowThreadProcessId(hwnd, C.byref(pid))
    return pid.value == peer.proc.pid and peer.proc.poll() is None


class StepKeys:
    def __init__(self):
        self.held = None
        self.repeat_at = 0

    def poll(self, panel):
        if not panel.session:
            self.held = None
            return
        left, right = _down(LEFT), _down(RIGHT)
        if not left and not right:
            self.held = None
            return
        if (left and right) or any(map(_down, MODIFIERS)) or not _focused(panel):
            self.held = None
            return
        key = LEFT if left else RIGHT
        now = time.monotonic()
        repeat = key == self.held
        if repeat and now < self.repeat_at:
            return
        if panel.last is None or not panel.session.ready or panel.session.saving:
            return
        button = panel.prev if left else panel.next
        self.held = key
        self.repeat_at = now + (0.17 if repeat else 0.45)
        if not button.instate(["disabled"]):
            button.invoke()
