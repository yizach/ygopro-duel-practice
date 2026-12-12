import _winapi
import ctypes
import re
import shutil
from ctypes import wintypes

from engine import HERE


def prepare_bot(game):
    # BotHost loads SQLite before its first connection. The game table
    # and AI can start concurrently only after this directory is available.
    source = game / "WindBot/x64"
    target = HERE / "x64"
    if not (target / "sqlite3.dll").is_file():
        if not (source / "sqlite3.dll").is_file():
            raise FileNotFoundError(f"缺少 {source / 'sqlite3.dll'}，请检查 YGOPro 的 WindBot 安装。")
        if target.exists():
            raise FileNotFoundError(f"请检查练习目录下的 {target} 是否指向 WindBot 的 x64 文件夹。")
        _winapi.CreateJunction(str(source), str(target))


def client_directory(game):
    dest = HERE / "client"
    dest.mkdir(exist_ok=True)
    for folder in (
        "deck",
        "script",
        "fonts",
        "pics",
        "textures",
        "sound",
        "pack",
        "single",
        "expansions",
    ):
        src = game / folder
        if src.is_dir() and not (dest / folder).exists():
            _winapi.CreateJunction(str(src), str(dest / folder))
    for name in ("cards.cdb", "strings.conf", "lflist.conf", "bot.conf"):
        src, copy = game / name, dest / name
        if not copy.exists() or src.stat().st_mtime_ns != copy.stat().st_mtime_ns:
            shutil.copy2(src, copy)
    config = (game / "system.conf").read_text(encoding="utf-8-sig")
    config = re.sub(r"(?m)^quick_animation\s*=.*$", "quick_animation = 1", config)
    (dest / "system.conf").write_text(config, encoding="utf8")
    return dest


def dismiss_query(proc, *, clear_commands=False):
    """Request the stock client's CancelOrFinish for our local practice window."""
    if proc.poll() is not None:
        return False
    user32 = ctypes.windll.user32
    sent = False

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def find_window(hwnd, param):
        nonlocal sent
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value != proc.pid or not user32.IsWindowVisible(hwnd):
            return True
        title = ctypes.create_unicode_buffer(128)
        user32.GetWindowTextW(hwnd, title, len(title))
        if title.value.startswith("YGOPro"):
            if clear_commands:
                # The original client has no Cancel for the live command
                # bar. Close it locally after the server has detached its
                # response reader. The answer is discarded before repaint.
                rect = wintypes.RECT()
                if not user32.GetClientRect(hwnd, ctypes.byref(rect)) or user32.IsIconic(hwnd):
                    return False
                pos = (rect.right * 825 // 1024) | ((rect.bottom // 2) << 16)
                sent = bool(
                    user32.PostMessageW(hwnd, 0x0201, 1, pos)
                    and user32.PostMessageW(hwnd, 0x0202, 0, pos)
                )
                return False
            # Right button release is the client's normal cancel action.
            sent = bool(user32.PostMessageW(hwnd, 0x0205, 0, 0))
            return False
        return True

    user32.EnumWindows(find_window, 0)
    return sent
