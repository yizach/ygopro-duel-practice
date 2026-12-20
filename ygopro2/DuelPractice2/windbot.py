"""Locate a complete WindBot installation for this practice session."""
import os
from pathlib import Path
import re
import stat


def inspect_install(root):
    bot = root / "WindBot"
    missing = [name for name in ("bot.conf", "WindBot/WindBot.exe", "WindBot/x64/sqlite3.dll")
               if not (root / name).is_file()]
    if not any((bot / "Decks").glob("*.ydk")):
        missing.append("WindBot/Decks/*.ydk")
    if missing:
        raise ValueError("缺少 " + "、".join(missing))
    entries = {}
    config = (root / "bot.conf").read_text(encoding="utf-8-sig")
    for block in ("\n" + config).split("\n!")[1:]:
        lines = block.splitlines()
        if len(lines) < 2 or not lines[0].strip():
            continue
        match = re.search(r"(?:^| )Deck=(?:'([^']+)'|([\w-]+))(?: |$)", lines[1])
        if match:
            entries[lines[0].strip()] = match[1] or match[2]
    if not entries:
        raise ValueError("bot.conf 中没有可用的 AI 对手")
    return bot, entries


def locate(game, settings, choose):
    candidates = [game.parent / "ygopro", game]
    try:
        saved = Path(settings.read_text(encoding="utf-8-sig").strip())
        if saved.is_absolute():
            candidates.insert(0, saved)
    except (OSError, UnicodeError):
        pass
    problems = []
    for root in dict.fromkeys(candidates):
        try:
            return inspect_install(root)
        except (OSError, ValueError) as exc:
            problems.append(f"{root}\n{exc}")
    while True:
        selected = choose("\n\n".join(problems))
        if not selected:
            return None
        root = Path(selected)
        if root.name.lower() == "windbot" and (root / "WindBot.exe").is_file():
            root = root.parent
        try:
            result = inspect_install(root)
        except (OSError, ValueError) as exc:
            problems = [f"{root}\n{exc}"]
            continue
        settings.write_text(str(root), encoding="utf-8")
        return result


def select_install(parent, game, here):
    from tkinter import filedialog, messagebox

    def choose(detail):
        if not messagebox.askokcancel(
            "选择 WindBot 的安装位置",
            "未找到完整的 AI 文件。\n\n" + detail
            + "\n\n点「确定」选择可信的原版 ygopro 文件夹（包含 bot.conf 和 WindBot）。"
              "\n尚未安装时，请先通过 MyCard 安装 YGOPro。",
            parent=parent,
        ):
            return None
        return filedialog.askdirectory(
            parent=parent, title="选择含 bot.conf 和 WindBot 的 ygopro 文件夹",
            initialdir=game.parent, mustexist=True,
        )

    return locate(game, here / "windbot-path.txt", choose)


def prepare_bot(bot, here):
    """Only retarget a directory junction, never remove a real directory."""
    import _winapi

    source = bot / "x64"
    target = here / "x64"
    if not (source / "sqlite3.dll").is_file():
        raise FileNotFoundError(f"缺少 {source / 'sqlite3.dll'}，请重开练习面板。")
    if target.exists() and target.samefile(source):
        return
    if os.path.lexists(target):
        info = target.lstat()
        if getattr(info, "st_reparse_tag", 0) != stat.IO_REPARSE_TAG_MOUNT_POINT:
            raise FileExistsError(f"{target} 已存在且不是 WindBot 目录联接，请检查后重试。")
        target.rmdir()
    _winapi.CreateJunction(str(source), str(target))
