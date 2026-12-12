# YGOPro / YGOPro2 人机决斗练习

在本机人机对局里练习展开、试探手坑和比较不同路线。可以回到任意已记录的选择，接管对手，再从那里继续出牌。

## 下载安装

在 [Releases](https://github.com/yizach/ygopro-duel-practice/releases) 下载与客户端对应的 `win64.zip`。解压后，`人机决斗练习.exe` 应与游戏主程序位于同一目录。

| 客户端 | 下载 v1.0.0 | 解压位置 | 操作说明 |
| --- | --- | --- | --- |
| YGOPro | [YGOPro 练习插件](https://github.com/yizach/ygopro-duel-practice/releases/download/v1.0.0/YGOPro-DuelPractice-v1.0.0-win64.zip) | 含 `ygopro.exe` 和 `WindBot` 的文件夹 | [YGOPro 使用说明](ygopro/DuelPractice/使用说明.txt) |
| YGOPro2 | [YGOPro2 练习插件](https://github.com/yizach/ygopro-duel-practice/releases/download/v1.0.0/YGOPro2-DuelPractice-v1.0.0-win64.zip) | 含 `YGOPro2.exe` 的文件夹 | [YGOPro2 使用说明](ygopro2/DuelPractice2/使用说明.txt) |

需要 Windows x64、.NET Framework 4.x 和带 Tk 的 64 位 Python 3.11～3.14。选择起手时要看卡图，请在对应的 Python 环境执行 `python -m pip install Pillow`。游戏、卡库、卡片脚本、卡组和 WindBot 由本机客户端提供。

YGOPro2 会读取同级 `ygopro` 文件夹中的 `WindBot` 和 `bot.conf`。例如 `游戏\ygopro2\YGOPro2.exe` 对应 `游戏\ygopro\WindBot\WindBot.exe`。首次启动会在 `DuelPractice2\table` 创建练习牌桌，客户端更新后可能需要重新适配。

## 练习一次灰流丽的发动时机

1. 双击 `人机决斗练习.exe`，选择自己的卡组和带灰流丽的 AI 卡组。
2. 打开「我方起手」，选一张展开初动，勾选「只抽已选，不随机补齐」。在「对手起手」搜索并加入灰流丽。双方可独立设置起手数量及是否补齐。
3. 勾选「接管对手操作」，点击「开始新练习」。我方发动可被灰流丽无效的效果后，在对手视角决定是否连锁。随时可交还 AI。
4. 先走完一条路线，点「保存此步」。打开「局面预览」，按卡名、阶段或区域找到之前的连锁，跳转后点「从这里继续」，尝试另一个时机。改变选择会覆盖之后的步骤，想比较两条路线时请分别存档。

## 步骤、视角与录像

- 「上一步」「下一步」直接恢复本局内存快照。首次读取 `.ygostep` 时会重建快照，长对局需要更多时间。卡库、脚本和 AI 版本会影响旧档兼容性。
- 「局面预览」可对照双方手牌、场上卡片、墓地、除外、额外卡组、LP 和连锁。用「切换视角」暂停查看另一侧。
- 「显示对手手牌」默认关闭。打开后仅改变本机画面，决斗中的公开状态和卡片效果仍按规则处理。插件只用于练习面板创建的本机对局。
- 对局结束或确认投降后可保存最终路线的录像。YGOPro 使用 `.yrp`，双方起手数量不同时还需保留 `single` 中配套的 `DP_*.inc`。YGOPro2 使用 `.yrp3d`。录像位于对应客户端的 `replay` 文件夹。

## 从源码构建

在 Windows x64 的仓库根目录运行以下 PowerShell 命令。请将示例目录换成本机客户端路径，使用 [Mono.Cecil 0.11.6](https://www.nuget.org/packages/Mono.Cecil/0.11.6) 中的 `lib\net40\Mono.Cecil.dll`。打包脚本调用系统 .NET Framework 4.x 的 `csc.exe`。

```powershell
python -m pip install --target native/compiler ziglang==0.13.0
python native/build.py
python package.py --ygopro 'D:\Games\ygopro' --ygopro2 'D:\Games\ygopro2' --cecil 'D:\Tools\Mono.Cecil\lib\net40\Mono.Cecil.dll'
```

生成的两个安装包及 `SHA256SUMS.txt` 位于 `dist`。安装包里的 `native-source.zip` 保存对应端的原生代码和启动器源码，完整双端构建请使用本仓库的对应版本。

## 第三方代码与许可

- [moecube/ygopro](https://github.com/moecube/ygopro/tree/b2aaeaf943e2de6dd7d0a61f09599eb1e6a8f7c1) 的网络头文件及决斗消息处理逻辑用于 `native/ygopro/gframe` 和 `native/plugin/bridge.cpp`，后者针对本机练习作了调整。见 [GPL v2](native/ygopro/LICENSE)。
- [moecube/ygopro-core](https://github.com/moecube/ygopro-core/tree/ba5fb41c07d1141d610e2f852d634a9cd45303ca) 提供决斗内核，见 [MIT 许可](native/ygopro/ocgcore/LICENSE)。
- Lua 5.4.8 的内存分配适配了局面快照，见 [Lua 许可](native/lua/lua.h)。
- YGOPro2 包附带 Mono.Cecil 0.11.6，见 [Mono.Cecil 许可](ygopro2/DuelPractice2/Mono.Cecil.LICENSE.txt)。
