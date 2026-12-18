---
name: mcu-pin-config
description: MCU 引脚分配求解器与 Excel 复用表转换工具。当需要为 APM32/G32 等 MCU 规划无冲突外设引脚组合（USART/SPI/I2C/CAN/ETH/OTG-FS/OTG-HS/SWD/JTAG/MCO/SDIO/QSPI/定时器）、验证 LQFP/QFN/BGA 封装可行性、查询外设变种与封装、或将 .xlsx 引脚表转为 JSON 时使用。涵盖定时器各类用法的引脚需求：纯定时、PWM 输出、输入捕获、输出比较、互补 PWM、正交编码器、霍尔输入、外部脉冲计数（ETR）、刹车输入（BKIN）。不下载手册（用 geehy-datasheet-fetcher）或解析 PDF（用 mineru-pdf-parse）。
---

# MCU 引脚分配 SOP

> 用 `<SKILL_DIR>` 表示本 skill 根目录，从任意 CWD 均以绝对路径调用脚本。Windows 加 `-X utf8` 防 GBK 乱码；需 Python ≥ 3.10。求解仅用标准库；仅 Excel 转换需 `openpyxl`。

## 执行流程

### 1. 确认引脚表与封装
- **优先复用 `data/` 预置表**（极海芯片清单见 [`references/preset-chips.md`](references/preset-chips.md)），用 `packages` 核对精确封装键名：
  ```bash
  python -X utf8 "<SKILL_DIR>/scripts/find_pins.py" packages --pin-table "<SKILL_DIR>/data/APM32F427_5_3xG_V1.3.json"
  ```
- **仅当用户提供外部 `.xlsx`/`.xlsm` 需转换时**：sheet 名须含 `_OK`（其余跳过），须含 `名称/NAME`、`类型/TYPE`（`I/O` 与 `I/O (FT)` 均纳入）、`功能/FUNCTION/REMAP` 与封装列。
  - **🔴 CHECKPOINT · 🛑 STOP**：若用户要求写入/覆写 `<SKILL_DIR>/data/`，**必须先停止并告知覆写风险，待确认后再执行**；默认先输出到独立临时目录核验：
  ```bash
  python -X utf8 "<SKILL_DIR>/scripts/convert_pin_table_to_json.py" --dest "<独立输出目录>" "<path/to/pins.xlsx>"
  ```

### 2. 确认外设与变种语法
- 查看可用外设与变种：`python -X utf8 "<SKILL_DIR>/scripts/find_pins.py" list`
- **语法**（大小写不敏感，含空格变种加引号）：
  - 固定实例：`USART1`、`OTG-FS1`、`SPI1(with NSS)`、`SPI1(DO only)`、`I2C1(SMBus with alarm)`
  - 灵活实例（自动选不重复物理实例）：`USART`、`USART(hw flow-ctrl)`、`SPI(with NSS)`、`OTG-FS`、`OTG-HS`、`ETH(RMII)`、`SWD`、`JTAG(without NJTRST)`、`MCO`
  - 写法为 `外设(变种名)`，**勿擅加 `with`**（`with NSS` 是该变种原名；应写 `"ETH(RMII)"` 而非 `"ETH(with RMII)"`）。
  - 内置别名：`NSS↔CS/NCS/NSEL/STE`、`MOSI↔SIMO/DO`、`MISO↔SOMI/DI`、`SCK↔CLK/SCLK`、`SMBA↔SMBAI`、`CK↔CLK`、`SWCLK↔JTCK`、`SWDIO↔JTMS/SWD`、`SWO→TRACE_SWO/JTDO_SWO`、`MCO↔MCO_1/MCO1`、`MCO2→MCO_2`、`ETR↔CH1_ETR`、`CH1→CH1_ETR`。额外别名可用 `--alias <alias.json>`（`{"标准信号": ["表内别名"]}`）。
  - 注意：`ETH`、`SMC`、`DMC` 与 `TMR` 均无 `default` 变种，须显式指定：`"ETH(RMII)"`、`"SMC(LCD, 8080 16-bit)"`、`"DMC(16-bit, 4-bank)"`、`TMR3(4ch)`、`TMR3(encoder)`、`TMR3(timer only)`。不带括号会退码 `2` 并列出可用变种。`USBD`（USB Device，支持 `default` 与 `with NOE`）已内置兼容 `USBD_DM/DP`、`USBDDM/DP`、`USBD1DM/DP` 等全库命名。

#### 定时器（TMR）用法变种
定时器按“占用引脚的真实功能”划分变种。**TMR 无 `default` 变种**：不带括号（如 `TMR3`）会退码 `2` 并列出可用变种，必须显式写。**输入捕获 / 输出比较 / PWM 输出三者引脚需求完全相同**，故共用一批变种，无需分别定义：

| 变种写法 | 使用模式 | 需要的信号 | 备注 |
|---|---|---|---|
| `TMR3(timer only)` | 纯定时中断、基础时基 | *不占引脚* | 求解器只校验实例是否存在于引脚表，输出 `(不占用引脚)` |
| `TMR3(1ch)` / `(2ch)` / `(3ch)` / `(4ch)` | 普通 PWM、**输入捕获**、输出比较 | `CH1`（+`CH2`/`CH3`/`CH4`） | 捕获/比较/输出按通道数选 1~4ch；`4ch` 即 4 通道全量 |
| `TMR3(capture)` | **专用 CAP 焊盘**（表中无 `CHx`、只有 `CAP` 信号的实例） | `CAP` | 不是「捕获功能」，是「脚名叫 CAP」；见下方注 1 |
| `TMR3(encoder)` | 正交解码（编码器） | **同一实例**的 `CH1`+`CH2` | 与 `2ch` 同信号集，仅作语义区分 |
| `TMR3(hall)` | 三相霍尔（XOR） | `CH1`+`CH2`+`CH3` | |
| `TMR3(counter)` | 外部脉冲计数（从模式外部时钟） | `ETR` | 变种名是 `counter` 而不是 `ETR` |
| `TMR3(one-pulse)` | 单脉冲输出（ETR 触发） | `CH1`+`ETR` | |
| `TMR1(comp 1ch)` … `(comp 4ch)` | 互补 PWM | `CH1`/`CH1N` 逐对叠加 | 只有高级定时器（TMR1/TMR8 等）有 `CHxN` |
| `TMR1(1ch + BKIN)` / `(2ch + BKIN)` / `(3ch + BKIN)` | 带刹车输入的 PWM | `BKIN`+`CH1`.. | 刹车信号与普通/互补输出正交；`TMR16`/`TMR17` 用 `1ch + BKIN` 或 `comp 1ch + BKIN` |
| `TMR1(comp 1ch + BKIN)` / `(comp 3ch + BKIN)` | 互补 PWM + 刹车急停 | `BKIN`+`CH1`/`CH1N`×1 或 ×3 | 单相/三相电机驱动 |

- **`_ETR` 键的两种形态**：常规是独立键 `TMRn_ETR`（如 `TMR1_ETR`/`TMR3_ETR`/`TMR4_ETR`/`TMR8_ETR`，引脚与 `CHx` 无关）；**只有 DS 把该脚命名为 `TIMx_CH1_ETR` 时才出现合并键 `TMRn_CH1_ETR`**（当前全库以 TMR2 为典型，`CH1` 与 `ETR` 物理同脚）。两者已由内置别名 `ETR↔CH1_ETR`、`CH1→CH1_ETR` 覆盖，无需 `--alias`（`TMR2_CH1_ETR` 不是复合键缺陷，也不是“`_ETR` 必为 CH1”的依据）。
- **同一实例不能同时请求 `counter`（`ETR`）与 `1ch`~`4ch`（`CH1`）**：合并键芯片上二者抢同一根脚，会退码 `1`（即下条“同一外设实例被重复请求”）；需要这两个功能时换另一个定时器。
- **注 1 · 输入捕获不属于任何特定芯片**：所有 MCU 的 TMR 都支持输入捕获，硬件上就是 `CH1`~`CH4` 加边沿检测电路，引脚需求与 PWM 输出 / 输出比较完全相同 → 直接写 `1ch`~`4ch`（`TMR3(capture)` 与捕获模式**无关**）。只有表中该实例根本没有 `CHx`、只有 `CAP` 专用脚的极端情况（当前全库仅 GW3323 TMR3~5）才用 `capture`；同芯片的 PWM 走 `PWM0~2`。
- **一个实例只能选一个变种**：`TMR1(comp 3ch) TMR1(encoder)` 会退码 1，诊断写“同一外设实例被重复请求”；刹车这类可叠加的功能已内置在带 `+ BKIN` 的变种里，无需拆成两项。
- 定时器引脚表命名差异（非缺陷，使用前先看 `data/`）：`APM32F003*/A003*` 的 TMR1 另有 `TMR1A` 实例（写 `TMR1A(1ch)`）；`GW3323` 的 TMR3~5 只有 `CAP` 信号（`timer only` 或 `capture`，这三路的 PWM 在 `PWM0~2`）；`G32R501` 定时器按 `PWM1~8` + `QEP1/QEP2` 命名，**不属于 `TMR` 类型**，目前未建模。

### 3. 运行求解与核验
```bash
python -X utf8 "<SKILL_DIR>/scripts/find_pins.py" search \
  --pin-table "<SKILL_DIR>/data/APM32F427_5_3xG_V1.3.json" --package LQFP100 \
  "ETH(RMII)" OTG-FS "I2C1(SMBus with alarm)" "SPI3(DO only)" SWD
```
- `--peri-def <path>`（默认 `scripts/peri_def.json`）置子命令前后均可；加 `--json` 输出结构化 JSON。
- **退出码**：`0`=成功（零冲突）；`1`=无解（UNSAT）；`2`=参数/文件/封装/变种错误。

### 4. 失败处理（如果 X 失败 → Y）
| 现象 / 退出码 | 根因 | 处理动作 |
|---|---|---|
| `search` 退码 **`1`**（无解） | 缺信号或跨外设争同一物理脚 | 读 `原因:`，逐项单测 + 二分删减定位最小冲突核（MUS），给出经 `find_pins.py` **真实重跑退码 `0`** 的 Plan B（改灵活实例、换外设编号或换更大封装）。 |
| `search` 退码 **`2`**（封装错） | `--package` 与 JSON 键不匹配 | 按报错列表或 `packages` 核对精确键名（大小写、空格均不自动归一，建议精确传参；历史含空格键名如 `"LQFP 64"` 已在源表清洗时归一）。 |
| `search` 退码 **`2`**（外设/变种错） | 拼错或误加 `with` | 跑 `list` 核对；表内异名信号用 `--alias` 映射，勿改源 JSON。 |
| `search` 退码 **`1`** 且原因含“同一外设实例被重复请求” | 同一编号写了两遍（如 `TMR1(comp 3ch) TMR1(encoder)`） | 合并为一个变种或换另一个编号；每个实例只能选一个变种。 |
| `search` 退码 **`1`** 且原因为“`<表内无 TMRn>`” | 纯定时器（`timer only`）不占引脚、无法从引脚反推，求解器改查实例是否在表中 | 确认该编号在芯片上真实存在；表内无此定时器时属正常无解。 |
| `convert` 退码 **`1`/`2`** | 退码 `1` 无 `_OK` 工作表；退码 `2` 为 `.xls`/`.csv`、缺必填列或缺 `openpyxl` | 补 `_OK` 后缀或另存 `.xlsx`；缺包则 `pip install openpyxl`。 |

### 5. 改表约定（仅当你修改 `data/Geehy MCU Pin Table.xlsx` 时必读）
- **`data/Geehy MCU Pin Table.xlsx` 是唯一真源**，`data/*.json` 由 `<SKILL_DIR>/scripts/convert_pin_table_to_json.py` 重跑逐字节复现。要改输出就**改表不改代码**，不给求解器加特例、不动转换器正则。
- **写表铁律**：单元格里每个信号词必须是 `peri_def.json` 已定义的变种信号（`find_pins.py list` 能列出），否则是**死键** —— 不报错，但求解永远缺信号。DS 的 AF 格要把该脚上并列的功能名**都**落到单元格（如 `SPI1_NSS/I2S1_WS`）。
- **两处必须写规范名、切忌照抄手册**：I2S full-duplex 的扩展 SD 写 `I2S2_ext_SD`（不是 `I2S2ext_SD`）；以太网写 `ETH_MDC`/`ETH_MDIO`（不是 `ETH_MII_MDC`/`ETH_RMII_MDC`）。
- 源表脚注后缀 `(n)` 在清洗时已丢弃（如 `USART2_CTS(6)` → `USART2_CTS`）→ 脚注语义需回查 DS。

## 资源清单
- `scripts/find_pins.py`：主求解器（`list` / `packages` / `search`，支持双字母 BGA 如 `AA1`，对 APM32F10x/E10x/A10x 自动启用 AFIO 整组重映射约束）
- `scripts/f1_remap_groups.json`：F1/E1/A1 系列 AFIO 整组重映射档位定义（防止默认脚与重映射脚非法混搭，输出附带 `[AFIO: <档位>]` 提示）
- `scripts/peri_def.json`：外设与变种信号定义
- `scripts/normalization_signal.py`：信号名规范化公用模块
- `scripts/convert_pin_table_to_json.py`：`.xlsx`/`.xlsm` → JSON 转换器（不覆盖同前缀多版本 `_OK` sheet）
- `references/preset-chips.md`：预置芯片与封装清单

## 硬禁令
- **禁止**不跑 `find_pins.py` 编造引脚号；所有推荐方案必须实测退码 `0`。
- **禁止**未经确认直接用 `--dest <SKILL_DIR>/data` 覆写预置库。
- **禁止**向变种擅加 `with`（如 `ETH(with RMII)`）或向转换脚本传 `.csv`/`.xls`。
- **禁止**将退码 `1` 当成功，或在无解时不定位冲突就笼统作答。
