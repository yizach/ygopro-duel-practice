# YGOPro、YGOPro2 和 MDPro3 人机决斗练习

在本机练习单卡展开、比较不同路线，或亲自决定对手什么时候交手坑。可以随时回到已记录的选择点，查看双方局面，再换一种打法。仅用于练习面板创建的本机人机对局。

**v1.1.6 允许 YGOPro2 和 MDPro3 手选 WindBot 安装位置，无需移动游戏。** [详细更新日志](CHANGELOG.md) · [临时加卡](#add-card) · [同人卡安装与制卡说明](#custom)

## 1. 下载适合自己游戏的插件

**先看你平时打开的游戏主程序叫什么，再下载对应的一行。** 三个包各自独立。如果只玩 MyCard 版 MDPro3，只需下载第三行的插件，但仍需保留 YGOPro 的 AI 文件。

| 我玩的游戏 | v1.1.6 直接下载 | 游戏主程序 | 插件文件夹 | 详细用法 |
| --- | --- | --- | --- | --- |
| YGOPro | [下载 YGOPro 插件](https://github.com/yizach/ygopro-duel-practice/releases/download/v1.1.6/YGOPro-DuelPractice-v1.1.6-win64.zip) | `ygopro.exe` | `DuelPractice` | [操作说明](ygopro/DuelPractice/使用说明.txt) |
| YGOPro2 | [下载 YGOPro2 插件](https://github.com/yizach/ygopro-duel-practice/releases/download/v1.1.6/YGOPro2-DuelPractice-v1.1.6-win64.zip) | `YGOPro2.exe` | `DuelPractice2` | [操作说明](ygopro2/DuelPractice2/使用说明.txt) |
| MDPro3（MyCard 版） | [下载 MDPro3-MyCard 插件](https://github.com/yizach/ygopro-duel-practice/releases/download/v1.1.6/MDPro3-MyCard-DuelPractice-v1.1.6-win64.zip) | `MDPro3.exe` | `DuelPracticeMD` | [操作说明](mdpro3/DuelPracticeMD/使用说明.txt) |

也可以打开 [发布页](https://github.com/yizach/ygopro-duel-practice/releases/tag/v1.1.6)，展开页面下方的 **Assets**，选择文件名以 `-win64.zip` 结尾的对应版本。`Source code` 和绿色的 **Code → Download ZIP** 提供源码，里面没有编译好的启动器。`SHA256SUMS.txt` 用于核对文件，普通安装可以跳过。

[安装前准备](#prepare) · [解压到哪里](#install) · [第一次练习](#practice) · [练习手坑](#ash) · [回退与存档](#steps) · [更新与排错](#help)

<a id="prepare"></a>
## 2. 安装前准备

1. **先准备游戏。** 使用 64 位 Windows。插件包不含游戏、卡库、卡组或 AI。先启动一次原版游戏，确认能打开卡组编辑器，保存至少一个卡组，再退出游戏。
2. **确认有 WindBot。** 在 `ygopro` 文件夹里查找 `bot.conf` 和 `WindBot\WindBot.exe`，保留配套卡组。YGOPro2 和 MDPro3 也可以在首次启动时选择原版 YGOPro 文件夹。缺少时请先通过 MyCard 安装带 WindBot 的 YGOPro。
3. **安装运行环境。** 需要 .NET Framework 4.x 和带 Tcl/Tk 的 64 位 Python 3.11 至 3.14。还没装 Python 时，可从 [Python 官方 Windows 下载页](https://www.python.org/downloads/windows/) 选择这个范围内的 **Windows installer (64-bit)**。保留 Tcl/Tk 和 pip 组件，安装器如有 **Add python.exe to PATH** 选项，建议勾选。
4. **想在自选起手时看卡图**，按 `Win + R`，输入 `cmd`，回车，在黑色窗口里执行 `python -m pip install Pillow`。没有 Pillow 仍可按卡名或卡号选牌。图片来自本机游戏资源。

<details>
<summary>已经装过 Python，如何确认能用？</summary>

打开命令提示符，复制下面这一行并回车。

```bat
python -c "import sys,struct,tkinter; print(sys.version.split()[0], struct.calcsize('P')*8, 'Tk OK')"
```

如果看到类似 `3.12.8 64 Tk OK`，说明这个 Python 是 64 位，具备图形界面组件。若提示找不到 `python`，可以将命令开头的 `python` 换成 `py` 再试。安装了多个版本时，请让 Pillow 和启动器使用同一套 Python。

</details>

<a id="install"></a>
## 3. 解压和启动

1. 找到游戏安装目录。桌面有游戏快捷方式时，可以右键选择「打开文件所在的位置」。如果只看到 MyCard 启动器，请继续找到具体游戏的文件夹。
2. 右键下载的 ZIP，选择「全部解压」。进入解压后的文件夹，找到 **`人机决斗练习.exe` 和旁边的整个插件文件夹**。两项一起复制到游戏主程序所在的位置。不要隔着压缩包运行，也不要只复制一个 EXE。
3. 对照下图检查层级。以 `D:\Games` 为例，盘符和上级目录可以不同。下图为三个客户端共用一套 AI 的布局，其他安装位置见下方说明。

```text
D:\Games\
├─ ygopro\
│  ├─ ygopro.exe
│  ├─ bot.conf
│  ├─ WindBot\
│  │  └─ WindBot.exe
│  ├─ 人机决斗练习.exe     ← 使用 YGOPro 插件时加到这里
│  └─ DuelPractice\
│     └─ panel.py
├─ ygopro2\
│  ├─ YGOPro2.exe
│  ├─ 人机决斗练习.exe     ← 使用 YGOPro2 插件时加到这里
│  └─ DuelPractice2\
│     └─ panel.py
└─ mdpro3\
   ├─ MDPro3.exe
   ├─ 人机决斗练习.exe     ← 使用 MDPro3（MyCard 版）插件时加到这里
   └─ DuelPracticeMD\
      └─ panel.py
```

4. **双击游戏目录中的 `人机决斗练习.exe`。** 如果看见「我的卡组」「AI 对手」「先后手」，就已打开练习面板。以后练习都从这里进。三个启动器同名，请分别放进各自的游戏目录。

### YGOPro2 和 MDPro3 的 AI 放在哪里？

- **原版 YGOPro 装在别处**　直接启动练习。如果提示找不到完整的 AI，点「确定」，选含 `bot.conf` 和 `WindBot` 的原版游戏文件夹，例如 `D:\MyCardLibrary\ygopro`。只选择自己信任的安装目录，无需搬文件或手动创建目录联接。
- **已把 AI 放在游戏里**　请确认 `bot.conf` 和整个 `WindBot` 文件夹与 `YGOPro2.exe` 或 `MDPro3.exe` 并排放置。单独复制 `WindBot.exe` 无法运行。请保留 `WindBot\x64\sqlite3.dll`、`WindBot\Decks` 下的卡组及其余配套文件。
- **查找顺序**　先检查上次手选的位置，再检查与客户端文件夹同级的 `ygopro`，最后检查客户端自身目录。缺文件时会继续查找。要清除手选记录，关闭插件后只删除 `DuelPractice2` 或 `DuelPracticeMD` 内的 `windbot-path.txt`。

> **MDPro3 用户**　当前适配 MyCard 版，使用 `Data\locales\zh-CN\cards.cdb` 中文卡库。打开面板时会在后台加载牌桌，这时就能选卡组和起手。首次启动或机械硬盘读取资源时可能需要多等一会儿。结算并选择是否保存录像后会回到面板，下一局可复用牌桌。关闭面板才会退出后台牌桌。

<a id="practice"></a>
## 4. 先开一局，再试自选起手

**使用超先行卡**　已有卡包时，把 `ygopro-super-pre.ypk` 原样放进所用游戏的 `expansions` 文件夹（MDPro3 里叫 `Expansions`），无需解压。三个客户端可以各放一份。重新打开面板后，练习插件和 WindBot 使用同一份合并卡库，更新卡包也请重开面板。安装包不含卡包本身。

选择起手、开局或读档时如有缺卡，窗口会列出缺失卡号。超先行卡可点「下载超先行包」或「备用下载」。同人卡请向作者索取对应卡包。点「打开扩展目录」放入文件，插件不会自动下载。自选起手时可搜「皮呐」「皮纳」或卡号。

<a id="custom"></a>
### 使用同人卡与自制脚本

**卡包和卡组分开放。** 以一套名为「星光」的自制卡为例，插件安装包需要解压，作者给的 `.ypk` 保持原样即可。

| 游戏 | 卡包放在游戏目录下 | 卡组放在游戏目录下 |
| --- | --- | --- |
| YGOPro、YGOPro2 | `expansions/星光.ypk` | `deck/星光.ydk` |
| MDPro3（MyCard 版） | `Expansions/星光.ypk` | `Deck/星光.ydk` |

1. 如果作者只给了卡包，放好后在游戏中组一副包含自制卡的卡组并保存。`.ydk` 只记录卡号，不能单独提供新卡数据或效果。
2. 关闭并重新打开「人机决斗练习.exe」，选中这副卡组，点「我方起手」，搜索卡名或卡号。选一张卡并勾选「只抽已选，不随机补齐」，即可练单卡展开。对手起手也可单独指定。
3. 多个不同名称的 `.ypk` 可与超先行包共存。不要保留卡号冲突的旧包。替换卡包或脚本后重开面板。旧存档建议配合保存时的卡包版本使用。

### 制卡作者如何打包

示例卡号为 `199876123`。用 ZIP 格式压缩以下内容，再把文件扩展名改成 `.ypk`。打开包后应直接看到卡库、script 和 pics，避免外面多套一层文件夹。

```text
我的同人卡.ypk
├─ mycards.cdb
├─ script/
│  └─ c199876123.lua
└─ pics/
   └─ 199876123.jpg
```

- 使用标准 YGOPro SQLite 卡库，`datas` 存属性、种类和攻守等数据，`texts` 存名称、效果说明和提示。两表的 id、卡组卡号、脚本和卡图文件名必须对应。不同卡包请用不同的卡号和卡库文件名。
- 调试时可直接将上述三项放进游戏扩展目录。改动或移除文件后，关闭并重新打开练习面板。不要同时留着同一张卡的新旧版本。
- 自定义包支持当前练习内核能执行的 `script/c卡号.lua`。依赖其他内核专用接口、外部模块或替换全局脚本库的卡包可能需要作者适配。请只使用可信来源的脚本。
- 每个包内单份卡库最多 32 MB，单份脚本需小于 1 MB，每包脚本总计最多 64 MB。起手面板按需读取 JPG、PNG、WebP 卡图，单图上限 16 MB。为兼容三个牌桌，建议使用 JPG。

[缺卡、卡图和效果排查](CHANGELOG.md#如何排查)

### 开始练习

第一次可以先选好「我的卡组」「AI 对手」和「我方先攻」，直接点「开始新练习」。保留练习面板，可以勾选「面板置顶」。如果只看得到游戏，按 `Alt + Tab` 切回面板。

想固定起手时，在**开始新练习之前**点「我方起手」或「对手起手」。输入卡名或卡号，左键点选，右键减少一张，选完点「确定」。两边可以分别设置。

| 想练什么 | 怎么设置 |
| --- | --- |
| 随机起手 | 点「全随机」再点「确定」，默认发 5 张 |
| 只用一张初动 | 选 1 张，勾选「只抽已选，不随机补齐」 |
| 固定一张，再随机一张 | 把起手张数设为 2，选 1 张，取消勾选「只抽已选，不随机补齐」 |
| 固定两张配合 | 选 2 张，勾选「只抽已选，不随机补齐」 |
| 对手使用我的另一个卡组 | 「AI 对手」选「P2-自选卡组」，再选「对手卡组」 |

只能选择对应主卡组里实际存在的卡和数量。未发的卡留在卡组里，后攻的正常抽卡仍会发生。

<a id="add-card"></a>
### 对局中临时加卡

**用「死者苏生」试一次**

1. 等到主要阶段可以出牌，在练习面板点「临时加卡…」。
2. 输入「死者苏生」或卡号 `83764718`，在左边选中卡片，右边可以核对卡图和效果。
3. 左下角默认选「我方」。点「加入手牌」后，若墓地有合法目标且满足发动条件，就可以直接发动。也可以选择「对手」，给对手补一张手坑再接管操作。
4. 按 ← 回到加卡前，按 → 恢复加卡后的局面。回退后换一张卡或换一个去处，会替换后续路线。想保留两条路线，请先点「保存此步」。

**三个去处有什么区别**

| 按钮 | 加入后的状态 |
| --- | --- |
| 加入手牌 | 直接多一张手牌，不触发抽卡或检索事件 |
| 放到主卡组顶 | 放到最上面，原有顺序不变。后续照常受抽卡、洗牌等效果影响 |
| 加入额外卡组 | 里侧加入融合、同调、超量或连接怪兽。仍需满足召唤条件 |

可以从全卡库搜索，包括已安装的超先行卡和同人卡。每次加一张，保存在本局的独立步骤里，原始 `.ydk` 保持不变。「局面预览…」支持按卡名或卡号搜索加卡步骤。存档请用 v1.1.4 或更新版读取。

按钮变灰时，等到轮到你选择或回退到已有的可操作步骤。加卡不会重开已经生成的选卡列表，需要改变检索或选对象的范围时，先回到发动前再加卡。暂停时加卡后请点「从这里继续」。

### 关于录像

YGOPro2 和 MDPro3 从 v1.1.5 开始修复了临时加卡后回放出现卡背、未知卡图的问题。更新不会改写旧录像。若有原练习存档，可在新版读取，跳到要保留的步骤后结束对局并重新保存录像。

- YGOPro2 和 MDPro3 继续使用 `.yrp3d` 录像，记录最终路线的加卡消息。
- 经典版 YGOPro 的原生 `.yrp` 只记录玩家回答，无法表达中途加卡。最终路线包含加卡时，正常结束或投降后会自动在 `DuelPractice/saves` 生成「临时加卡_」开头的 `.ygostep`，请从练习面板点「读取存档」。没有加卡的路线仍按原流程保存录像。直接关闭窗口前请手动存档。

<a id="ash"></a>
## 5. 让对手自己决定，还是亲手交灰流丽？

| 面板选项 | 实际作用 |
| --- | --- |
| 显示对手手牌 | 默认关闭。开启后仅在练习画面显示，不会触发公开手牌的卡片效果 |
| 切换视角 | 暂停后从另一边看局面。点「从这里继续」回到当前操作方 |
| 接管对手操作 | 对手有选择时自动切到对手一侧，由你决定怎么操作。点「交还 AI」恢复自动操作 |

**试一次「增援」与「灰流丽」的交手**

1. 我方选一副含「增援」和可检索的 4 星以下战士族怪兽的卡组，选先攻。「我方起手」加入「增援」，勾选「只抽已选，不随机补齐」，点「确定」。
2. 对手选一副带「灰流丽」的卡组。在「对手起手」里搜「灰流丽」，加入一张，点「确定」。如果搜不到，换一副实际含有它的卡组。
3. **先勾选「接管对手操作」，再点「开始新练习」。** 我方发动「增援」后，轮到对方选择时，对手会来到牌桌下方。
4. 此时 `C1` 是已发动的「增援」，「可连锁」列出的灰流丽还没有发动。选它响应后，才会成为 `C2`。如果选择不响应，就可以观察「增援」后续如何结算。
5. 想比较两条路线，先「保存此步」，再在「局面预览…」找到对手决定是否连锁的那一步，双击跳回，点「从这里继续」，改选另一种操作。

<a id="steps"></a>
## 6. 回退、跳步、存档和录像

- **方向键快捷操作**　在练习牌桌或控制面板按 **←** 回到上一步，按 **→** 前往下一步。按住可连续移动，松开即停。输入跳转步数时方向键仍用于移动光标。
- **上一步 / 下一步**　在已经记录的选择点之间移动。步骤从 0 开始，选卡、选位置和连锁都可能单独占一步。「下一步」只能前往已记录的后续步骤。
- **找某个场面**　点「局面预览…」，搜索卡名、卡号或阶段，也可以把范围切到「墓地」「连锁」或「本步变化」。单击一行先看双方手牌、场上、墓地、除外、额外卡组和 LP。双击该行才会跳转。已知步数也可以直接输入并点「跳转」。
- **从这里继续**　跳转后会暂停。点此按钮才恢复操作。出现新的选择时，原路线后面的记录可能被覆盖。想留两个分支，请先存档，再把新路线另存为不同文件名。
- **下次接着练**　点「保存此步」生成 `.ygostep`，默认保存在对应插件文件夹的 `saves` 里。重新启动面板后点「读取存档」。首次读档需要重建快照，长对局会多等一会儿。
- **只想回看**　正常结束或投降后，按提示选择保存录像。经典版含临时加卡的路线会自动保存为练习存档，详见[临时加卡](#add-card)。直接关窗口不会触发结算。录像保留最终路线，放在游戏的 `replay` 文件夹。YGOPro2 和 MDPro3 使用 `.yrp3d`。YGOPro 使用 `.yrp`，双方起手张数不同时还要保留 `single` 里的配套 `DP_*.inc` 文件。

<a id="help"></a>
## 7. 更新与常见问题

**从旧版升级**　先保存当前练习并关掉面板。备份对应插件文件夹里的 `saves` 和自己另存的 `.ygostep`。按第 3 节重新复制同一客户端的新版文件，合并文件夹并替换同名插件文件。无需替换游戏主程序。插件的 `client`、`table` 和 `x64` 可能连接到游戏原始资源目录，请勿逐层进入清空。

| 遇到的情况 | 先检查这里 |
| --- | --- |
| 下载后找不到启动器 | 检查下载的是带 `win64.zip` 的安装包，进入解压后的文件夹查看 |
| 提示请把插件解压到游戏目录 | 检查游戏 EXE 和练习 EXE 是否并排放置，插件文件夹内能否直接看到 `panel.py` |
| 提示缺少 Python 或双击没反应 | 按第 2 节检查位数与 Tk。可在插件文件夹地址栏输入 `cmd` 并回车，再运行 `python -X utf8 panel.py` 查看详细提示 |
| 找不到 AI 或 WindBot | 检查 `ygopro\bot.conf` 和 `ygopro\WindBot\WindBot.exe`。YGOPro2 和 MDPro3 可按第 3 节直接选择原版游戏文件夹 |
| 我的卡组列表为空 | 在对应游戏里保存一副卡组，检查 `deck` 目录下有 `.ydk` 文件，再重新打开面板 |
| 选牌只能看到卡名 | 检查本机卡图资源和 Pillow。暂时没有图片时仍能按卡名或卡号选择 |
| 回退按钮暂时不可用 | 等 AI 操作或结算完成，出现下一个可以选择的时点。请使用练习面板上的按钮 |
| 旧存档校验失败 | 卡库、脚本和 AI 更新都可能影响旧档兼容性。保留原存档，尽量使用保存时的版本 |
| 客户端更新后无法生成牌桌 | 重开练习面板让插件重新适配。仍失败时，请附上游戏版本、操作步骤和插件目录中生成的 `prepare.log`（如有）到 [Issues](https://github.com/yizach/ygopro-duel-practice/issues) 反馈 |

## 从源码构建

在 Windows x64 的仓库根目录运行以下 PowerShell 命令。请将示例目录换成本机客户端路径，使用 [Mono.Cecil 0.11.6](https://www.nuget.org/packages/Mono.Cecil/0.11.6) 中的 `lib\net40\Mono.Cecil.dll`。打包脚本调用系统 .NET Framework 4.x 的 `csc.exe`。

```powershell
python -m pip install --target native/compiler ziglang==0.13.0
python native/build.py
python package.py --ygopro 'D:\Games\ygopro' --ygopro2 'D:\Games\ygopro2' --cecil 'D:\Tools\Mono.Cecil\lib\net40\Mono.Cecil.dll'
```

生成的三个安装包及 `SHA256SUMS.txt` 位于 `dist`。安装包里的 `native-source.zip` 保存对应端的原生代码和启动器源码，完整构建请使用本仓库的对应版本。

## 第三方代码与许可

- [moecube/ygopro](https://github.com/moecube/ygopro/tree/b2aaeaf943e2de6dd7d0a61f09599eb1e6a8f7c1) 的网络头文件及决斗消息处理逻辑用于 `native/ygopro/gframe` 和 `native/plugin/bridge.cpp`，后者针对本机练习作了调整。见 [GPL v2](native/ygopro/LICENSE)。
- [moecube/ygopro-core](https://github.com/moecube/ygopro-core/tree/ba5fb41c07d1141d610e2f852d634a9cd45303ca) 提供决斗内核，见 [MIT 许可](native/ygopro/ocgcore/LICENSE)。
- Lua 5.4.8 的内存分配适配了局面快照，见 [Lua 许可](native/lua/lua.h)。
- YGOPro2 和 MDPro3（MyCard 版）安装包附带 Mono.Cecil 0.11.6，见 [Mono.Cecil 许可](ygopro2/DuelPractice2/Mono.Cecil.LICENSE.txt)。
