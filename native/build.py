from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import os
import subprocess

base = Path(__file__).resolve().parent
root = base / "ygopro"
zig = Path(os.environ.get("ZIG_EXE", base / "compiler/ziglang/zig.exe"))
if not zig.is_file():
    raise SystemExit("Set ZIG_EXE or install ziglang==0.13.0 into native/compiler")
src = list((root / "ocgcore").glob("*.cpp")) + [
    base / "plugin/bridge.cpp",
    base / "plugin/arena.cpp",
    base / "lua/onelua.c",
]
obj = base / "objects"
obj.mkdir(exist_ok=True)


def build(p):
    out = obj / (p.stem + ".o")
    subprocess.run(
        [
            zig,
            "c++",
            "-target",
            "x86_64-windows-gnu",
            "-std=c++17",
            "-O1",
            "-g0",
            "-DNDEBUG",
            "-DMAKE_LIB",
            "-DOCGCORE_EXPORT_FUNCTIONS",
            "-I" + str(base / "lua"),
            "-I" + str(root / "ocgcore"),
            "-I" + str(root / "gframe"),
            "-x",
            "c++",
            "-c",
            p,
            "-o",
            out,
        ],
        check=True,
    )
    return out


with ThreadPoolExecutor(4) as pool:
    objs = list(pool.map(build, src))
subprocess.run(
    [
        zig,
        "c++",
        "-target",
        "x86_64-windows-gnu",
        "-shared",
        "-s",
        *objs,
        "-o",
        base / "plugin/practice.dll",
    ],
    check=True,
)
