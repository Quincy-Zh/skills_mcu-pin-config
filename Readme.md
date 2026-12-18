# mcu-pin-config

MCU 外设引脚分配求解器与 Excel 引脚复用表转换工具。完整使用流程、参数说明与预置芯片速查请以 [`SKILL.md`](SKILL.md) 和 [`references/preset-chips.md`](references/preset-chips.md) 为准。

## 快速验证

```bash
# 查看支持的外设与变种
python -X utf8 scripts/find_pins.py list

# 查看某芯片预置封装
python -X utf8 scripts/find_pins.py packages --pin-table data/G32R501.json

# 搜索引脚分配方案
python -X utf8 scripts/find_pins.py search --pin-table data/G32R501.json --package LQFP80 UART
```
