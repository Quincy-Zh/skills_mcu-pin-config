#!/usr/bin/env python3
# Copyright (c) 2026 Quincy.W
# SPDX-License-Identifier: MIT

"""信号名称标准化模块

MCU 外设信号名称标准化处理模块，负责将各种格式的信号名称
转换为统一的标准格式，便于后续处理和匹配。

支持的输入信号格式：
    1. 外设名称 + 序号 + 下划线 + 信号名（如 SPI1_TX）
    2. 外设名称 + 下划线 + 信号名（如 SPI_TX、MCO_2）
    3. 外设名称 + 信号名（如 SPITX）
    4. 外设名称 + A-Z 序号 + 下划线 + 信号名（如 SPIA_TX -> SPI0_TX）
    5. 独立无下划线信号名（如 SWDIO、SWCLK、JTCK、MCO）

函数:
    normalization(signal_in) -> (peri_name, peri_index, signal_name) | None
    unpack_signal_name(signal_in) -> (peri_name, peri_index, signal_name) | None
"""

from __future__ import annotations

import re

# 外设名称前缀（构造正则时按长度降序，避免 OSC 截胡 OSC32 等长前缀）
PERIPHERAL_PREFIXES = (
    "ADC",
    "CAN",
    "DAC",
    "DMC",
    "ETH",
    "I2C",
    "I2S",
    "JTCK",
    "JTDI",
    "JTDO",
    "JTMS",
    "MCO",
    "NJTRST",
    "OSC",
    "OSC32",
    "OTG-FS",
    "OTG-HS",
    "QSPI",
    "RTC",
    "SDIO",
    "SMC",
    "SPI",
    "SWCLK",
    "SWDIO",
    "SWO",
    "TMR",
    "TRACE",
    "UART",
    "USART",
    "WKUP",
)

# 按长度降序排列，确保长前缀优先匹配
_SORTED_PREFIXES = sorted(PERIPHERAL_PREFIXES, key=len, reverse=True)
_PREFIX_PATTERN = "|".join(re.escape(p) for p in _SORTED_PREFIXES)
_PREFIX_NORM_PATTERN = "|".join(
    re.escape(p.replace("-", "_")) for p in _SORTED_PREFIXES
)

# 记录常见信号别名（转换阶段用于统一为标准信号名）
SIGNAL_ALIAS = {
    "SPI": {
        # CS
        "NSS": "CS",
        "NSEL": "CS",
        "STE": "CS",
        # SCK
        "CLK": "SCK",
        "SCLK": "SCK",
        # MOSI
        "SIMO": "MOSI",  # G32R5xx
        "DO": "MOSI",  # GW3323
        # MISO
        "SOMI": "MISO",  # G32R5xx
        "DI": "MISO",  # GW3323
    },
    "QSPI": {
        "SS_N": "CS",
        "SCLK": "SCK",
    },
    "I2C": {
        "SMBAI": "SMBA",
    },
    "TRACE": {
        "CLK": "CK",
    },
    "DMC": {
        "CK": "CLK",
    },
}

# "外设信号"正则表达式（兼容 Python 3.10+，不使用 PEP 701 嵌套引号）
rex_peri = re.compile(r"^(" + _PREFIX_PATTERN + r")(\S*)$")
rex_peri_normalized = re.compile(r"^(" + _PREFIX_NORM_PATTERN + r")(\S*)$")
# 外设的"信号"正则表达式
rex_signal_name = re.compile(r"^([A-Z0-9]+)_(\S+)$")


def unpack_signal_name(signal_in: str) -> tuple[str, str, str] | None:
    """拆解信号名为 (peri_name, peri_index, signal_name)，无法识别时返回 None。"""
    if not signal_in or not isinstance(signal_in, str):
        return None
    cleaned = signal_in.strip()
    if not cleaned:
        return None

    # 先尝试原始正则
    m = rex_peri.match(cleaned)
    if not m:
        # 备用：下划线规范化正则（处理 OTG_FS1_DM / OTG-FS1_DM 等）
        m = rex_peri_normalized.match(cleaned.replace("-", "_"))
        if not m:
            return None
        peri_name_raw = m.group(1)
        func_signal_name = m.group(2)
        peri_name = (
            peri_name_raw.replace("_", "-", 1)
            if "_" in peri_name_raw
            else peri_name_raw
        )
    else:
        peri_name = m.group(1)
        func_signal_name = m.group(2)

    if not func_signal_name:
        # 独立裸信号名（如 SWDIO、SWCLK、JTCK、MCO、NJTRST）
        return peri_name, "", peri_name

    if func_signal_name[0] == "_":
        # [外设]_[信号名称]
        peri_index = ""
        signal_name = func_signal_name[1:]
    else:
        ms = rex_signal_name.match(func_signal_name)
        if not ms:
            # [外设][信号名称]
            peri_index = ""
            signal_name = func_signal_name
        else:
            # [外设][序号]_[信号名称]
            peri_index, signal_name = ms.group(1), ms.group(2)

    return peri_name, peri_index, signal_name


def normalization(signal_in: str) -> tuple[str, str, str] | None:
    """把非正规化信号名称标准化为 (peri_name, peri_index, signal_name)。"""
    res = unpack_signal_name(signal_in)
    if res is None:
        return None

    peri_name, peri_index, signal_name = res

    if len(peri_index) == 1 and "A" <= peri_index <= "Z":
        # 将单字母 A-Z 序号转为数字：A->0, B->1 ...
        peri_index = f"{ord(peri_index) - ord('A')}"

    if peri_name in SIGNAL_ALIAS and signal_name in SIGNAL_ALIAS[peri_name]:
        signal_name = SIGNAL_ALIAS[peri_name][signal_name]

    return peri_name, peri_index, signal_name
