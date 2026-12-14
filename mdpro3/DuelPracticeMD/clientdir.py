import _winapi
import ctypes as C
from ctypes import wintypes as W
import shutil
import subprocess
import hashlib
import re
from engine import HERE


def table_window(process, show):
    """Only change the top-level Unity window belonging to our local table."""
    if not process or process.poll() is not None:
        return False
    user = C.windll.user32
    found = False

    @C.WINFUNCTYPE(W.BOOL, W.HWND, W.LPARAM)
    def visit(hwnd, _):
        nonlocal found
        pid = W.DWORD()
        user.GetWindowThreadProcessId(hwnd, C.byref(pid))
        if pid.value != process.pid:
            return True
        name = C.create_unicode_buffer(128)
        user.GetClassNameW(hwnd, name, len(name))
        if name.value != "UnityWndClass":
            return True
        found = True
        if show:
            user.ShowWindowAsync(hwnd, 9)
            user.SetForegroundWindow(hwnd)
        elif user.IsWindowVisible(hwnd):
            user.ShowWindowAsync(hwnd, 0)
        return False

    user.EnumWindows(visit, 0)
    return found


def link(src, dst):
    if src.is_dir() and not dst.exists():
        _winapi.CreateJunction(str(src), str(dst))


def refresh(src, dst):
    if (
        not dst.exists()
        or dst.stat().st_mtime_ns != src.stat().st_mtime_ns
        or dst.stat().st_size != src.stat().st_size
    ):
        shutil.copy2(src, dst)


def prepare_bot(game):
    # BotHost loads SQLite before its first connection. The game table
    # and AI can start concurrently only after this directory is available.
    source = game.parent / "ygopro/WindBot/x64"
    target = HERE / "x64"
    if not (target / "sqlite3.dll").is_file():
        if not (source / "sqlite3.dll").is_file():
            raise FileNotFoundError(f"缺少 {source / 'sqlite3.dll'}，请检查 YGOPro 的 WindBot 安装。")
        if target.exists():
            raise FileNotFoundError(f"请检查练习目录下的 {target} 是否指向 WindBot 的 x64 文件夹。")
        _winapi.CreateJunction(str(source), str(target))


def client_directory(game):
    dest = HERE / "table"
    dest.mkdir(exist_ok=True)
    for folder in ("Deck", "script", "Picture", "Puzzle", "Expansions", "Video",
                   "specials", "MonoBleedingEdge", "D3D12"):
        link(game / folder, dest / folder)
    (dest / "replay").mkdir(exist_ok=True)
    for name in ("MDPro3.exe", "UnityPlayer.dll", "UnityCrashHandler64.exe"):
        refresh(game / name, dest / name)
    settings = dest / "Data"
    settings.mkdir(exist_ok=True)
    for f in (game / "Data").iterdir():
        if f.is_dir():
            link(f, settings / f.name)
        elif f.name.lower() == "config.conf":
            # Some random animated sleeves render magenta on restored boards.
            # Keep specific selections and use stock sleeves for random slots.
            config = f.read_text(encoding="utf-8-sig")
            # Only the private practice table needs the same expansions as the engine.
            config = re.sub(r"(?m)^Expansions->0$", "Expansions->1", config)
            # Avoid simultaneous video decoders and disk seeks on rapid rewinds.
            config = re.sub(r"(?m)^VideoCard->1$", "VideoCard->0", config)
            for seat, sleeve in enumerate((1070001, 1070002)):
                config = re.sub(rf"(?m)^DuelProtector{seat}->9999$",
                                f"DuelProtector{seat}->{sleeve}", config)
            (settings / f.name).write_text(config, encoding="utf-8")
        elif f.name.lower() not in ("hosts.conf", "hosts2.conf"):
            refresh(f, settings / f.name)
    src = game / "MDPro3_Data"
    data = dest / src.name
    managed = data / "Managed"
    managed.mkdir(parents=True, exist_ok=True)
    if managed.resolve() != managed.absolute() or managed.samefile(src / "Managed"):
        raise ValueError("练习数据路径异常。")
    for f in src.iterdir():
        if f.name == "Managed":
            continue
        if f.is_dir():
            link(f, data / f.name)
        else:
            refresh(f, data / f.name)
    for f in (src / "Managed").glob("*.dll"):
        if f.name != "Assembly-CSharp.dll":
            refresh(f, managed / f.name)
    base = src / "Managed/Assembly-CSharp.dll"
    exe = HERE / "PracticeView.exe"
    key = hashlib.sha256(base.read_bytes() + exe.read_bytes()).hexdigest()
    stamp = dest / "version.txt"
    if not (managed / base.name).exists() or not stamp.exists() or stamp.read_text() != key:
        tmp = managed / "Practice.tmp"
        tmp.unlink(missing_ok=True)
        result = subprocess.run(
            [exe, base, tmp], creationflags=subprocess.CREATE_NO_WINDOW, capture_output=True
        )
        if result.returncode:
            (HERE / "prepare.log").write_bytes(result.stderr)
            raise ValueError("无法适配当前 MDPro3 客户端，详见 prepare.log。")
        tmp.replace(managed / base.name)
        stamp.write_text(key)
    return dest
