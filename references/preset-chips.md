# 预置芯片引脚表速查

所有文件位于 `<SKILL_DIR>/data/` 目录，可直接传给 `find_pins.py search --pin-table`。
文件名取自源表名（`Geehy MCU Pin Table.xlsx` 的 `_OK` 工作表，去掉 `_OK` 后缀），括号内为该封装的引脚数。
封装名也可通过 `python -X utf8 <SKILL_DIR>/scripts/find_pins.py packages --pin-table <json>` 实时查询。

| JSON 文件 | 可用封装（引脚数） |
|---|---|
| `data/APM32A003F6Ux_V1.0.json` | `QFN20`(20) |
| `data/APM32A072xBTx_V1.1.json` | `LQFP48`(48), `LQFP64`(64) |
| `data/APM32A091RCT7_V1.2.json` | `LQFP64`(64) |
| `data/APM32A103CBT7_V1.3.json` | `LQFP48`(48) |
| `data/APM32A103RCTx_V1.1.json` | `LQFP64`(64) |
| `data/APM32A103xET7_V1.2.json` | `LQFP64`(64), `LQFP100`(100) |
| `data/APM32A407xGT7_V1.5.json` | `LQFP100`(100), `LQFP144`(144) |
| `data/APM32E030x8_V1.4.json` | `TSSOP20`(20), `QFN28`(29), `QFN32`(33), `LQFP32`(32), `LQFP48`(48), `QFN48`(48), `LQFP64`(64) |
| `data/APM32E103VET6S_V1.5.json` | `LQFP100`(100) |
| `data/APM32E103xCxE_V1.9.json` | `QFN48`(48), `LQFP48`(48), `LQFP64`(64), `LQFP100`(100), `LQFP144`(144) |
| `data/APM32F003F6Ux_V1.4.json` | `QFN20`(20) |
| `data/APM32F003x4x6_V2.4.json` | `TSSOP20`(20), `SOP20`(20), `QFN20`(20) |
| `data/APM32F030x6x8_V2.0.json` | `LQFP64`(64), `LQFP48`(48), `QFN48`(48), `LQFP32`(32), `QFN32`(33) |
| `data/APM32F030xC_V1.6.json` | `LQFP48`(48), `LQFP64`(64) |
| `data/APM32F051x6x8_V1.9.json` | `LQFP64`(64), `LQFP48`(48), `QFN48`(48), `LQFP32`(32), `QFN32`(33) |
| `data/APM32F072x8xB_V2.0.json` | `LQFP100`(100), `LQFP64`(64), `LQFP48`(48), `QFN48`(48) |
| `data/APM32F091xBxC_V1.6.json` | `LQFP48`(48), `QFN48`(48), `LQFP64`(64), `LQFP100`(100) |
| `data/APM32F103RCT7_V1.2.json` | `LQFP64`(64) |
| `data/APM32F103x4x6x8_V1.5.json` | `QFN36`(36), `LQFP48`(48), `LQFP64`(64) |
| `data/APM32F103xB_D_version_V2.2.json` | `QFN36`(36), `LQFP48`(48), `LQFP64`(64), `LQFP100`(100) |
| `data/APM32F103xB_E_version_V1.5.json` | `QFN36`(36), `LQFP48`(48), `LQFP64`(64), `LQFP100`(100) |
| `data/APM32F103xC_V2.1.json` | `LQFP48`(48), `LQFP64`(64), `LQFP100`(100) |
| `data/APM32F103xDxE_V2.2.json` | `LQFP64`(64), `LQFP100`(100), `LQFP144`(144) |
| `data/APM32F107_105xx_V1.2.json` | `LQFP64`(64), `LQFP100`(100) |
| `data/APM32F402xB_V1.4.json` | `QFN36`(36), `QFN48`(48), `LQFP48`(48), `LQFP64`(64) |
| `data/APM32F403xB_V1.0.json` | `QFN36`(36), `QFN48`(48), `LQFP48`(48), `LQFP64`(64) |
| `data/APM32F405xG_407xExG_C_ver.json` | `LQFP64`(64), `LQFP100`(100), `LQFP144`(144), `LQFP176`(176), `BGA176`(176), `BGA100`(96) |
| `data/APM32F405xG_407xExG_V1.7.json` | `LQFP64`(64), `LQFP100`(100), `LQFP144`(144), `LQFP176`(176) |
| `data/APM32F411xCxE_V1.9.json` | `LQFP100`(100), `LQFP64`(64), `LQFP48`(48), `QFN48`(48) |
| `data/APM32F415xG_417xExG_V1.8.json` | `LQFP64`(64), `LQFP100`(100), `LQFP144`(144), `LQFP176`(176) |
| `data/APM32F427_5_3xG_V1.3.json` | `QFN48`(48), `LQFP48`(48), `LQFP64`(64), `LQFP100`(100), `LQFP144`(144), `BGA100`(100) |
| `data/G32A1085_1065_1045_V1.2.json` | `QFN32`(33), `LQFP48`(48), `LQFP64`(64) |
| `data/G32R430_V1.1.json` | `UFBGA64`(64), `QFN60`(60), `QFN48`(48), `QFN32`(32) |
| `data/G32R501_V1.7.json` | `LQFP100`(100), `LQFP80`(80), `LQFP64`(64), `QFN56`(56) |
| `data/GW3323_V0.2.json` | `QFN40`(41) |
