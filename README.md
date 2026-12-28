# Relic Loom · 遗物工坊

**[下载 Windows x64 版](https://github.com/BadChromium/RelicLoom/releases/download/v1.0.0/RelicLoom-v1.0.0-Windows-x64.zip)** · [版本说明](https://github.com/BadChromium/RelicLoom/releases/tag/v1.0.0) · [下载对应源码](https://github.com/BadChromium/RelicLoom/archive/refs/tags/v1.0.0.zip)

Relic Loom 是《艾尔登法环：黑夜君临》的 Windows 遗物管理工具。你可以在游戏关闭时读取库存、比较配装，也可以在脱机游戏中按自己的规则清理仓库或筛选商店十连。

本项目基于 [limbic07/NRrelics 3.1.2](https://github.com/limbic07/NRrelics/tree/3.1.2) 独立维护，沿用其库存同步、评分和配装求解等实现。感谢 **limbic07 和所有 NRrelics 贡献者**。Relic Loom 有独立的版本号和发布页，不是 NRrelics 的官方更新，也与游戏官方无关。

> [!WARNING]
> **首次使用前，请在游戏关闭时独立备份存档。** 仓库清理和商店筛选会在游戏里实际操作。**F10 开始当前任务，F11 停止后续操作，不能撤销已经完成的交易。** 请只在允许的脱机环境中使用自动化，并自行确认游戏服务条款。

## 下载安装

1. 在 [GitHub Releases](https://github.com/BadChromium/RelicLoom/releases/latest) 的 **Assets** 中下载 `RelicLoom-v1.0.0-Windows-x64.zip`。无需安装 Python。`Source code (zip)` 是源码，不含可执行文件。
2. 将**整个压缩包**解压到一个新的可写目录。保留 `RelicLoom.exe` 旁的 `_internal` 文件夹，不要只复制 EXE，也不要直接在压缩包内运行。
3. 双击 `RelicLoom.exe`。在 **设置 → 通用设置** 核对 Steam 目录和游戏程序。未找到唯一安装时，点击“选择游戏”并指定本机的 `nightreign.exe`。
4. 初次使用建议先在 **存档管理** 核对账号，再到 **遗物管理 → 刷新库存** 选择角色。只想查看遗物或计算配装时，**不需要按 F10**。

## 选择任务

| 想做什么 | 在哪里操作 | 对游戏的影响 |
| --- | --- | --- |
| 查找已有遗物 | 遗物管理 → 刷新库存 | 只读解析存档。手动添加、编辑和删除只影响本地库存数据库 |
| 比较遗物组合 | 配装优化 → 计算最优与达标组合 | 按流派、器皿和必备条件计算，不会替你在游戏中换装 |
| 整理仓库 | 仓库清理 → 售出或收藏 | 操作游戏内的已有遗物。售出结算后不能用 F11 撤销 |
| 筛选新遗物 | 商店筛选 → 开始购买 | 消耗暗痕，可连续购买多批。启用 SL 后可能恢复存档 |
| 备份或恢复进度 | 存档管理 | 恢复会覆盖当前进度，操作前请核对账号和备份时间 |

### 配装与自动筛选有什么区别？

配装优化用混合整数线性规划（MILP）比较整套遗物。选择流派、调整必备条件和评分后，可以用“查看遗物组合”和“继续寻找下十套”比较方案。

仓库和商店逐件判断是否合格，**不使用配装总分代替筛选条件**。两者共用同一套匹配规则，预设可以共享，也可以在设置中拆分。

### 筛选规则示例

假设普通模式下启用一套双有效预设，要求同时满足下面两组，且所列词条都已选入有效范围：

| 必须组 | 可接受的词条 |
| --- | --- |
| 第一组 | `生命力+1` **或** `生命力+2` |
| 第二组 | `提升物理攻击力+2` |

`生命力+2` 和 `提升物理攻击力+2` 一起出现时，两组都满足。只有 `生命力+2` 时，哪怕还有别的有效词条，也不能替代第二组。切换成三有效后，还需要第三条不同的有效正面词条。

- **组内任一，组间全部。** 旧版扁平必须词条仍要求逐条精确命中，不会自动放宽等级。同族提示仅供选择，冲突提示不代表游戏一定能生成某种组合。
- 每套启用的专用预设单独判断。有效范围是通用预设与**该套**专用预设的并集，必须词条也计入数量。同一正面词条不重复计数，不跨专用预设拼数。
- 深夜黑名单例外只对当前预设生效，容忍的负面词条不计入有效数。仓库仅在未启用专用预设时单独使用通用预设，商店则会在所有专用预设均未命中后再试通用预设。
- 命中专用预设、有效词条至少三条且识别确定时才标为完美。商店可选“发现完美遗物时停止”，默认关闭。仓库会保留合格遗物并继续。识别不完整或保护状态不明时不自动售出或取消收藏。

## 游戏内操作

请先确认游戏处于**脱机模式**，使用简体中文、默认按键、16:9 窗口或无边框模式，客户区至少 1280×720。仓库清理建议将亮度设为 5。运行中请保持游戏前台无遮挡，不要操作键鼠。若 F11 注册失败，请先释放热键并重新注册。

- **游戏已运行**：核对进程和窗口后连接，不重复启动。请自行确认已脱机，并选好角色。窗口最小化、进程不唯一或路径不符时停止。
- **游戏未运行**：启动任务时直接运行 `nightreign.exe`。仅在游戏目录缺少 `steam_appid.txt` 时创建它，内容为 `2622380`。不会覆盖已有文件。确认标题画面的脱机状态和“继续游戏”后进入最近存档，不改选角色。

### 仓库清理

先核对预设、普通或深夜模式、清理方式和数量上限，再点击“清理 (F10)”。程序会从圆桌厅堂进入遗物仪式，已在目标页时不重复传送。售出前要求初始待售金额为 `+0`，随后逐件识别、勾选，确认前核对金额和对话框，结算后核对库存与余额。正常流程不需要分批确认。

如果识别或位置不确定，程序会重新截图或停止，不会盲目重发操作键。连接已有游戏时，恢复提示超过 15 秒未处理会停止；自行启动的游戏遇到此类异常会直接停止。**中断后先检查是否还有未提交的勾选**，不要直接确认售出。“清空记录”不会修改游戏库存。

### 商店筛选

先核对原石类型、预设和停止条件，再点击“开始购买(F10)”。普通十连需要 6,000 暗痕，深夜十连需要 18,000 暗痕。程序核对商品、数量、总价和扣款，再逐件处理结果。**如果显示“待核实”，先检查结果页和余额，不要补按 F 或重复购买。**

普通购买和仓库清理不创建自动存档副本。只有商店启用“根据合格遗物数量停止”（SL）时，才为每个账号复用一个自动回滚点。恢复会覆盖回滚点之后的进度，累计命中数不等于最终持有数。自动回滚点不能代替独立备份。

## 升级与预设

关闭程序，备份旧版的 `data/`，再把新版本解压到其他目录。Windows 版的配置、个人预设、库存数据库和备份在 EXE 旁的 `data/`，不是 `_internal/data/`。**不要用旧版整个 `data/` 覆盖新源码或内置资源。**

- 默认共享商店和仓库预设。需要不同规则时，在设置中点击“拆分预设”，再按目标导入。导入前请确认来源及覆盖范围，每个目标只保留一份导入前副本。
- 使用旧版两份筛选预设时，程序关闭后可将 `presets_shop.json` 和 `presets_repo.json` 放入用户 `data/`。已有同名文件时建议改用设置页导入。旧版平铺规则无需手动迁移；**不要把分组预设交给不支持分组的旧程序清理**。
- 如需将自己的规则作为恢复默认值，可把两份原始筛选文件一起放入 `data/screening_defaults/`。不要只放一份或使用空白备份。配装评分单独保存在 `data/presets_loadout.json` 时，不会被筛选导入覆盖。
- 还未独立保存配装库时，优先保留原分级预设。仅商店换成旧规则时优先沿用仓库侧分级；两边都已换成旧规则时尝试原共享分级，再回退到内置库。匹配历史保存在 `data/relic_history.jsonl`。

## 从源码运行

下载 [v1.0.0 源码](https://github.com/BadChromium/RelicLoom/archive/refs/tags/v1.0.0.zip) 并解压。在含 `main.py` 的目录打开 PowerShell，确认 `python --version` 为 **Python 3.11 x64** 后执行：

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe main.py
```

如需构建 Windows 版，在新的源码目录中执行以下命令。`requirements-build.txt` 包含运行依赖和该版本使用的构建工具版本。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-build.txt
.\.venv\Scripts\python.exe -m PyInstaller --clean NRrelic_Bot.spec
```

输出目录是 `dist/RelicLoom/`。请勿将正在使用的程序目录作为构建输出。发布包另随附依赖许可，详见 [第三方声明与源码来源](THIRD_PARTY_NOTICES.txt)。

## 致谢与许可

Relic Loom 从 [NRrelics 3.1.2](https://github.com/limbic07/NRrelics/tree/3.1.2) 和此前的 [社区版本](https://github.com/BadChromium/NRrelics/tree/loom-v1.0.0) 延续而来。独立维护的改动包括分组必须词条、筛选与配装库分离、前台启动与导航、售出和购买结果核对。请将本版本的问题提交到 [Relic Loom Issues](https://github.com/BadChromium/RelicLoom/issues)，不要附上个人存档、账号信息或未脱敏的日志。

- 词条目录使用 [ip1259 的参数表](https://github.com/ip1259/Elden-Ring-Nightreign-Legal-Relic-Generator/blob/aee6cba271501f95633fb662a6736cd6de2bae54/AttachEffectParam.csv)。[参数快照](data/affix_parameters/AttachEffectParam.csv) 和 [GPLv3 许可](data/affix_parameters/LICENSE) 随附。词条冲突类别参考 [slavone 的解析实现](https://github.com/slavone/nighreign_relic_calculator/blob/3cc38a5cdfd37865e7888064251d156d5abd5825/parse_relics.mjs)。
- 只读解析使用的参数和中文名称来自 [alfizari/Elden-Ring-Nightreign-Save-Editor](https://github.com/alfizari/Elden-Ring-Nightreign-Save-Editor/tree/0d2ad1494c372098e689c23159656df70ff2d76d)。[数据和 MIT 许可](data/relic_validation/LICENSE-MIT.txt) 随附。
- OCR 使用 [RapidOCR](https://github.com/RapidAI/RapidOCR) 和 [PaddleOCR](https://github.com/PaddlePaddle/PaddleOCR) 的识别模型。界面使用 PySide6 与 PySide6-Fluent-Widgets，图像处理使用 OpenCV，配装求解使用 SciPy。

本发行版采用 [GNU 通用公共许可证第 3 版](LICENSE)（`GPL-3.0-only`），允许按许可条款修改和再分发，不提供担保。第三方组件和数据保留各自的版权及许可。本声明不变更上游仓库的许可。
