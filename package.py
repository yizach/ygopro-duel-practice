"""Build Windows launchers and package three local practice clients."""
import argparse
import hashlib
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parent
NATIVE = ROOT / 'native'
DIST = ROOT / 'dist'
CSC = Path(os.environ['WINDIR']) / 'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
VERSION = 'v1.1.6'
MODULES = ('additions', 'board', 'clientdir', 'engine', 'hands', 'navigation', 'panel', 'perspective',
           'preview', 'recording', 'session', 'prerelease')


def compile_cs(source, output, reference, target='exe', extra=()):
    subprocess.run([CSC, '/nologo', '/optimize+', '/platform:x64', '/codepage:65001',
                    f'/target:{target}', f'/out:{output}',
                    *[f'/reference:{item}' for item in reference], source, *extra], check=True)


def source_archive(output, edition):
    with ZipFile(output, 'w', ZIP_DEFLATED) as sources:
        for folder in ('lua', 'ygopro', 'ygopro/ocgcore', 'ygopro/gframe', 'plugin'):
            for path in sorted((NATIVE / folder).iterdir()):
                if path.suffix in ('.c', '.cpp', '.h', '.cs') or path.name == 'LICENSE':
                    sources.write(path, path.relative_to(ROOT))
        sources.write(NATIVE / 'build.py', 'native/build.py')
        sources.write(edition / 'Launch.cs', edition.name + '/Launch.cs')
        sources.write(edition / '安装必读.txt', edition.name + '/安装必读.txt')
        sources.write(ROOT / 'package.py', 'package.py')
        sources.write(ROOT / 'README.md', 'README.md')


def package(suffix, stage, args):
    game = 'MDPro3' if suffix == 'MD' else 'YGOPro' + suffix
    folder = 'DuelPractice' + suffix
    edition = ROOT / game.lower()
    plugin = edition / folder
    launcher = stage / '人机决斗练习.exe'
    compile_cs(edition / 'Launch.cs', launcher, ['System.Windows.Forms.dll'], 'winexe')
    files = [plugin / (name + '.py') for name in MODULES]
    files.extend([plugin / 'botdecks.json', plugin / '使用说明.txt', stage / 'BotHost.exe',
                  NATIVE / 'plugin/practice.dll', stage / 'native-source.zip'])
    source_archive(stage / 'native-source.zip', edition)
    if suffix in ('2', 'MD'):
        files.append(plugin / 'windbot.py')
        references = [args.cecil]
        if suffix == '2':
            references.append(args.ygopro2 / 'YGOPro2_Data/Managed/UnityEngine.CoreModule.dll')
        compile_cs(plugin / 'PracticeView.cs', stage / 'PracticeView.exe', references,
                   extra=[NATIVE / 'plugin/PracticeCardFields.cs'])
        files.extend([plugin / 'PracticeView.cs', stage / 'PracticeView.exe', args.cecil,
                      plugin / 'Mono.Cecil.LICENSE.txt'])
    label = 'MDPro3-MyCard' if suffix == 'MD' else game
    path = stage / f'{label}-DuelPractice-{VERSION}-win64.zip'
    with ZipFile(path, 'w', ZIP_DEFLATED) as archive:
        archive.write(launcher, launcher.name)
        archive.write(edition / '安装必读.txt', '安装必读.txt')
        archive.write(ROOT / 'CHANGELOG.md', '更新日志.md')
        for file in files:
            archive.write(file, f'{folder}/{file.name}')
    return path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--ygopro', type=Path, required=True)
    parser.add_argument('--ygopro2', type=Path, required=True)
    parser.add_argument('--cecil', type=Path, required=True, help='Mono.Cecil 0.11.6 net40 DLL')
    args = parser.parse_args()
    if args.cecil.name != 'Mono.Cecil.dll':
        parser.error('Expected Mono.Cecil.dll')
    DIST.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=DIST) as temp:
        stage = Path(temp)
        compile_cs(NATIVE / 'plugin/BotHost.cs', stage / 'BotHost.exe',
                   [args.ygopro / 'WindBot/WindBot.exe'])
        bundles = [package(suffix, stage, args) for suffix in ('', '2', 'MD')]
        checksums = stage / 'SHA256SUMS.txt'
        with checksums.open('w', encoding='ascii', newline='\n') as out:
            for bundle in bundles:
                digest = hashlib.sha256(bundle.read_bytes()).hexdigest()
                out.write(f'{digest}  {bundle.name}\n')
        for path in [*bundles, checksums]:
            path.replace(DIST / path.name)
            print(path.name)


if __name__ == '__main__':
    main()
