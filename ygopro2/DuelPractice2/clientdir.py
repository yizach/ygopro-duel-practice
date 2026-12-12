import _winapi
import shutil
import subprocess
import hashlib
from engine import HERE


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


def client_directory(game):
    dest = HERE / "table"
    dest.mkdir(exist_ok=True)
    for folder in (
        "deck",
        "script",
        "picture",
        "texture",
        "sound",
        "puzzle",
        "icon",
        "pack",
        "cdb",
        "expansions",
        "MonoBleedingEdge",
    ):
        link(game / folder, dest / folder)
    (dest / "config").mkdir(exist_ok=True)
    (dest / "replay").mkdir(exist_ok=True)
    for name in ("YGOPro2.exe", "UnityPlayer.dll", "UnityCrashHandler64.exe"):
        refresh(game / name, dest / name)
    for f in (game / "config").iterdir():
        if (
            f.name not in ("hosts.conf", "config.conf")
            and f.is_file()
            and f.suffix in (".conf", ".txt")
        ):
            refresh(f, dest / "config" / f.name)
    config = (game / "config/config.conf").read_text(encoding="utf-8-sig")
    (dest / "config/config.conf").write_text(config, encoding="utf-8")
    link(game.parent / "ygopro/WindBot/x64", HERE / "x64")
    src = game / "YGOPro2_Data"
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
            raise ValueError("无法适配当前 YGOPro2 客户端，详见 prepare.log。")
        tmp.replace(managed / base.name)
        stamp.write_text(key)
    return dest
