#!/usr/bin/env python3
# Copyright (c) 2026 Quincy.W
# SPDX-License-Identifier: MIT

"""MCU 外设引脚分配求解器。

根据芯片引脚复用表（JSON）和外设变种定义（peri_def.json），
通过回溯搜索为给定封装寻找物理引脚零冲突的外设引脚分配方案。

支持子命令：
    list     打印所有支持的外设类型及其变种信号列表
    packages 列出指定引脚表 JSON 中包含的所有封装名及规模
    search   搜索外设引脚分配方案（退出码: 0=成功, 1=无解, 2=参数/配置错误）

示例：
    python -X utf8 find_pins.py list
    python -X utf8 find_pins.py packages --pin-table data/APM32F427.json
    python -X utf8 find_pins.py search --pin-table data/APM32F427.json --package LQFP100 "ETH(RMII)" OTG-FS "SPI1(DO only)" SWD
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections import defaultdict
from itertools import product

# 确保从任意工作目录运行都能导入同目录模块
_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

from normalization_signal import unpack_signal_name

# 内置信号别名（运行时按顺序尝试匹配）
SIGNAL_ALIASES: dict[str, list[str]] = {
    "NSS": ["CS", "NCS", "NSEL", "STE"],
    "CS": ["NSS", "NCS", "NSEL", "STE"],
    "MOSI": ["SIMO", "DO"],
    "SIMO": ["MOSI", "DO"],
    "MISO": ["SOMI", "DI"],
    "SOMI": ["MISO", "DI"],
    "SCK": ["CLK", "SCLK"],
    "CLK": ["CK", "SCK", "SCLK"],
    "CK": ["CLK", "SCK"],
    "SMBA": ["SMBAI"],
    "SMBAI": ["SMBA"],
    "SWCLK": ["JTCK"],
    "JTCK": ["SWCLK"],
    "SWDIO": ["JTMS", "SWD"],
    "JTMS": ["SWDIO"],
    "SWO": ["TRACE_SWO", "JTDO_SWO"],
    "MCO": ["MCO_1", "MCO1"],
    "MCO1": ["MCO_1", "MCO"],
    "MCO2": ["MCO_2"],
    # 源表把 CH1 与 ETR 共用脚写作 TMRn_CH1_ETR（不是 TMRn_ETR），故两者都映射到 CH1_ETR
    "ETR": ["CH1_ETR"],
    "CH1": ["CH1_ETR"],
    # SMC 跨系列命名兼容（F1/E1/A1 叫 NADV 且 CLE/ALE 复用在 A16/A17；F411 源表写作 NEW）
    "NL": ["NADV"],
    "NADV": ["NL"],
    "CLE": ["A16"],
    "ALE": ["A17"],
    "NWE": ["NEW"],
    # DMC 2-bank 模式下单根 Bank 线在 F427 表中叫 BA0，在 F407/E103 表中叫 BA
    "BA": ["BA0"],
}

# 自动启用 AFIO 整组重映射约束的芯片文件名正则（APM32F10x / E10x / A10x）
_F1_REMAP_CHIP_RE = re.compile(r"^APM32[FEA]10\d", re.IGNORECASE)

# 允许不带外设前缀直接以裸信号键名匹配的全局外设类型
_BARE_SIGNAL_TYPES = {"SWD", "JTAG", "MCO"}


def _load_json(path: str, label: str) -> dict:
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except OSError as exc:
        raise ValueError(f'无法读取 {label} 文件 "{path}": {exc}') from exc
    except json.JSONDecodeError as exc:
        raise ValueError(f'{label} 文件 "{path}" 不是合法 JSON: {exc}') from exc
    if not isinstance(data, dict):
        raise ValueError(f'{label} 文件 "{path}" 顶层必须为 JSON 对象')
    return data


def _merge_aliases(custom_alias: dict | None) -> dict[str, list[str]]:
    merged: dict[str, list[str]] = {k: list(v) for k, v in SIGNAL_ALIASES.items()}
    if not custom_alias:
        return merged
    for key, val in custom_alias.items():
        if not isinstance(key, str):
            raise ValueError(f"别名键必须为字符串，收到: {key!r}")
        if isinstance(val, str):
            vals = [val]
        elif isinstance(val, list) and all(isinstance(x, str) for x in val):
            vals = val
        else:
            raise ValueError(f'别名 "{key}" 的值必须为字符串或字符串列表')
        k_up = key.strip()
        bucket = merged.setdefault(k_up, [])
        for item in vals:
            item_s = item.strip()
            if item_s and item_s not in bucket:
                bucket.append(item_s)
    return merged


def _norm_pad_label(pad: object) -> str:
    return str(pad).strip().upper()


def _extract_gpio_port(gpio_name: str) -> str:
    """从引脚名中提取规范 GPIO 端口名（如 'PA0-WKUP' -> 'PA0'）。"""
    m = re.match(r"^(P[A-Z]\d+)", str(gpio_name).strip().upper())
    return m.group(1) if m else str(gpio_name).strip().upper()


def _detect_default_remap_groups(pin_table_path: str) -> dict | None:
    """若引脚表属于 F1/E1/A1 系列，自动加载 AFIO 整组重映射定义。"""
    base = os.path.basename(pin_table_path)
    if not _F1_REMAP_CHIP_RE.match(base):
        return None
    default_path = os.path.join(_SCRIPT_DIR, "f1_remap_groups.json")
    if os.path.isfile(default_path):
        return _load_json(default_path, "f1_remap_groups")
    return None


def _format_pin(func: str, pad_label: str, pin_map: dict[str, str]) -> str:
    gpio = pin_map.get(pad_label)
    if gpio is None:
        # 大小写/首尾空白宽松查找
        for k, v in pin_map.items():
            if _norm_pad_label(k) == pad_label:
                gpio = v
                pad_label = str(k).strip()
                break
    if gpio:
        return f"{func}: {gpio} ({pad_label})"
    return f"{func}: ({pad_label})"


class PinMapper:
    def __init__(
        self,
        af_table: dict,
        peri_def: dict,
        pin_map: dict[str, str] | None = None,
        remap_groups: dict[str, dict[str, dict[str, str]]] | None = None,
    ):
        """
        af_table:     dict { "USART1_TX": {"pad-number": [...], "actual": ...}, ... }
        peri_def:     dict 从 peri_def.json 加载的外设变种定义
        pin_map:      dict { pad_label: gpio_name }，用于 AFIO 重映射组解析（可选）
        remap_groups: dict { inst_name: { group_name: { sig: gpio } } }（可选）
        """
        # 清洗键首尾空白，并同步索引连字符转下划线的形式（兼容 convert 输出的 OTG-FS1_DM）
        self.af_table: dict[str, dict] = {}
        for raw_key, val in af_table.items():
            clean_key = raw_key.strip()
            if not clean_key:
                continue
            if clean_key not in self.af_table:
                self.af_table[clean_key] = val
            norm_key = clean_key.replace("-", "_")
            if norm_key not in self.af_table:
                self.af_table[norm_key] = val
        self.peri_def = peri_def
        self.pin_map: dict[str, str] = {
            _norm_pad_label(k): v for k, v in (pin_map or {}).items()
        }
        self.remap_groups: dict[str, dict[str, dict[str, str]]] = {
            k.strip().upper().replace("-", "_"): v
            for k, v in (remap_groups or {}).items()
            if isinstance(v, dict)
        }
        # 按长度降序预排外设类型，避免短前缀抢先匹配
        self._sorted_ptypes = sorted(
            peri_def.keys(), key=lambda x: len(x), reverse=True
        )
        self.last_diagnostics: list[str] = []

    def _match_ptype(self, inst_name: str) -> tuple[str, dict, str]:
        """解析 (ptype_key, peri_variants, inst_suffix)，大小写不敏感。"""
        upper_name = inst_name.strip().upper()
        for key in self._sorted_ptypes:
            ku = key.upper()
            k_norm = ku.replace("-", "_")
            if upper_name.startswith(ku):
                return key, self.peri_def[key], upper_name[len(ku) :]
            if upper_name.startswith(k_norm):
                return key, self.peri_def[key], upper_name[len(k_norm) :]
        avail = ", ".join(sorted(self.peri_def.keys()))
        raise ValueError(f'未知外设类型: "{inst_name}"（可用类型: {avail}）')

    def _resolve_signal(
        self,
        inst_name: str,
        ptype_upper: str,
        sig: str,
        aliases: dict[str, list[str]],
        allow_bare: bool,
    ) -> str | None:
        """在 af_table 中查找单条信号（支持前缀、内置/自定义别名与无前缀裸信号）。"""
        cand_names = [sig] + aliases.get(sig, []) + aliases.get(sig.upper(), [])
        seen: set[str] = set()
        ordered: list[str] = []
        for c in cand_names:
            if c not in seen:
                seen.add(c)
                ordered.append(c)

        # 1) 优先查 <inst_name>_<sig/alias>，再兜底无下划线拼接 <inst_name><sig/alias>（如 USBD1DM/USBDDM）
        for name in ordered:
            full = f"{inst_name}_{name}"
            if full in self.af_table:
                return full
            compact = f"{inst_name}{name}"
            if compact in self.af_table:
                return compact
            # 若 alias 已包含完整前缀（如 TRACE_SWO）
            if name in self.af_table and (allow_bare or "_" in name):
                return name

        # 2) 无编号全局外设（如 SWD/JTAG/MCO）允许直接查裸键
        if allow_bare or ptype_upper in _BARE_SIGNAL_TYPES:
            for name in ordered:
                if name in self.af_table:
                    return name
        return None

    def _instance_key_exists(self, inst_name: str) -> bool:
        """表中是否存在 <inst_name>_xxx 这样的实例键。"""
        prefix = f"{inst_name.upper()}_"
        return any(k.upper().startswith(prefix) for k in self.af_table)

    def _ptype_has_instances(self, ptype: str) -> bool:
        """表中是否存在该外设类型的任一编号实例（如 TMR1_/TMR1A_）。"""
        pat = re.compile(
            rf"^{re.escape(ptype.upper().replace('-', '_'))}[0-9A-Z]*_"
        )
        return any(pat.match(k) for k in self.af_table)

    def _pinless_instance_ok(self, inst_name: str, ptype: str) -> bool:
        """无引脚变种的实例存在性校验。

        纯定时器这类变种不占引脚，求解器无法从引脚反推实例是否存在；
        若表内确有该类型实例但用户点名了一个不存在的编号（如 4 通道芯片要求
        TMR14），必须报无解而不能静默成功。表内完全没有该类型时从宽放行
        （数据缺失不应阻塞纯内核外设的规划）。
        """
        if not self._ptype_has_instances(ptype):
            return True
        if inst_name.upper() == ptype.upper().replace("-", "_"):
            return True  # 灵活实例，已由扫描保证存在
        return self._instance_key_exists(inst_name)

    def _expand_one(
        self,
        inst_name: str,
        ptype: str,
        variant_sigs: list[str],
        peri_variants: dict,
        aliases: dict[str, list[str]],
        allow_bare: bool = False,
    ) -> tuple[dict | None, list[str]]:
        """展开单个物理实例，返回 ({inst_name, ptype, signals}, missing_sigs)。"""
        ptype_upper = ptype.upper()
        signals: list[tuple[str, str]] = []  # (logical_sig, af_key)
        missing: list[str] = []

        for fs in peri_variants.get("force_", []):
            if fs in self.af_table:
                signals.append((fs, fs))
            else:
                missing.append(fs)

        for s in variant_sigs:
            found_key = self._resolve_signal(
                inst_name, ptype_upper, s, aliases, allow_bare=allow_bare
            )
            if found_key is not None:
                signals.append((s, found_key))
            else:
                missing.append(s)

        if missing:
            return None, missing

        # 同一实例内两个不同逻辑信号若映射到同一物理复用键（如 TMR2(one-pulse) 中 CH1 与 ETR
        # 同时映射到 TMR2_CH1_ETR），硬件上不可同时独立分配，直接判定该候选不可用
        seen_af_keys: dict[str, str] = {}
        for log_sig, af_key in signals:
            prev_sig = seen_af_keys.get(af_key)
            if prev_sig is not None:
                return None, [
                    f"{prev_sig} 与 {log_sig} 共用同一物理复用信号 {af_key}，无法同时使用"
                ]
            seen_af_keys[af_key] = log_sig

        if not signals and not self._pinless_instance_ok(
            inst_name, ptype
        ):
            return None, [f"<表内无 {inst_name}>"]

        return {
            "inst_name": inst_name,
            "ptype": ptype,
            "signals": signals,
        }, []

    def _expand_instance(
        self, inst_name: str, variant: str | None, aliases: dict[str, list[str]]
    ) -> tuple[bool, list[dict], list[str]]:
        """展开需求项，返回 (has_number, candidates, diagnostic_msgs)。"""
        ptype, peri_variants, suffix = self._match_ptype(inst_name)
        vname_raw = variant if variant else "default"
        matched_vname = None
        if vname_raw in peri_variants and vname_raw != "force_":
            matched_vname = vname_raw
        else:
            vlow = vname_raw.lower()
            for k in peri_variants:
                if k != "force_" and k.lower() == vlow:
                    matched_vname = k
                    break
        if matched_vname is None:
            avail = [k for k in peri_variants if k != "force_"]
            raise ValueError(
                f'变种 "{vname_raw}" 不存在（外设 {ptype} 可用变种: {avail}）'
            )
        vname = matched_vname
        variant_sigs = peri_variants[vname]
        has_number = bool(suffix)
        ptype_norm = ptype.upper().replace("-", "_")

        if has_number:
            normalized_name = f"{ptype_norm}{suffix}"
            c, missing = self._expand_one(
                normalized_name, ptype, variant_sigs, peri_variants, aliases
            )
            if c:
                return True, [c], []
            return (
                True,
                [],
                [f"{inst_name}({vname}) 缺失信号: {', '.join(missing)}"],
            )

        # 灵活实例：在 af_table 中扫描带编号实例（兼容 OTG-FS -> OTG_FS1/OTG_FS2 及无下划线 USBD1DM -> USBD1）
        found: set[str] = set()
        pat = re.compile(rf"^({re.escape(ptype_norm)}[A-Z0-9]+)_")
        sig_suffixes = "|".join(
            re.escape(s) for s in sorted(set(variant_sigs), key=len, reverse=True)
        )
        pat_compact = (
            re.compile(rf"^({re.escape(ptype_norm)}\d+)(?:{sig_suffixes})$")
            if sig_suffixes
            else None
        )
        for key in self.af_table:
            m = pat.match(key)
            if m:
                found.add(m.group(1))
            elif pat_compact is not None:
                mc = pat_compact.match(key)
                if mc:
                    found.add(mc.group(1))

        # 也检查无编号实例（如 ETH、OTG_FS、OTG_HS、SWD、JTAG、MCO、SDIO）
        candidates: list[dict] = []
        diags: list[str] = []
        if found:
            for name in sorted(found):
                c, missing = self._expand_one(
                    name, ptype, variant_sigs, peri_variants, aliases
                )
                if c:
                    candidates.append(c)
                else:
                    diags.append(f"{name} 缺 {', '.join(missing)}")

        # 若带编号候选为空，或本身允许无编号实例，尝试无编号形式
        if not candidates or ptype.upper() in _BARE_SIGNAL_TYPES:
            allow_bare = ptype.upper() in _BARE_SIGNAL_TYPES
            c, missing = self._expand_one(
                ptype_norm,
                ptype,
                variant_sigs,
                peri_variants,
                aliases,
                allow_bare=allow_bare,
            )
            if c and all(x["inst_name"] != c["inst_name"] for x in candidates):
                candidates.append(c)
            elif not candidates and missing:
                diags.append(f"{inst_name}({vname}) 缺失信号: {', '.join(missing)}")

        return False, candidates, diags

    def solve(
        self, required_instances: list[str], alias_map: dict | None = None
    ) -> list[dict] | None:
        """
        求解引脚分配方案。
        返回: list[{"inst_name": str, "ptype": str, "pins": [(func, pad_label, af_key), ...]}] 或 None
        """
        self.last_diagnostics = []
        aliases = _merge_aliases(alias_map)

        fixed: list[dict] = []
        flexible: list[dict] = []

        for raw_inst in required_instances:
            inst = raw_inst.strip()
            m = re.match(r"^([^()]+?)(?:\(([^()]+)\))?$", inst)
            if not m:
                raise ValueError(
                    f'外设需求格式无效: "{raw_inst}"，正确示例: USART1 或 "SPI1(with NSS)"'
                )
            inst_name = m.group(1).strip()
            variant = m.group(2).strip() if m.group(2) else None

            has_number, candidates, diags = self._expand_instance(
                inst_name, variant, aliases
            )
            if not candidates:
                detail = "; ".join(diags) if diags else "无可用引脚组合"
                self.last_diagnostics.append(f"{raw_inst}: {detail}")
                return None

            entry = {
                "raw": raw_inst,
                "inst_key": inst_name,
                "candidates": candidates,
            }
            if has_number:
                fixed.append(entry)
            else:
                flexible.append(entry)

        # 同名固定实例被请求多次（如 TMR1(comp 3ch) TMR1(encoder)）会让回溯必然无解，
        # 提前给出可读诊断，而不是笼统报"物理引脚冲突"
        seen_keys: set[str] = set()
        for entry in fixed:
            dup_key = entry["inst_key"].upper().replace("-", "_")
            if dup_key in seen_keys:
                self.last_diagnostics.append(
                    f'同一外设实例被重复请求: {entry["inst_key"]}'
                    "（一个实例只能选一个变种）"
                )
                return None
            seen_keys.add(dup_key)

        # MRV 排序：候选少的优先，候选相同时信号数多的优先
        def sort_key(item: dict) -> tuple[int, int]:
            cand_count = len(item["candidates"])
            sig_count = max(len(c["signals"]) for c in item["candidates"])
            return (cand_count, -sig_count)

        sorted_instances = sorted(fixed + flexible, key=sort_key)

        # 将全部物理引脚字符串映射为紧凑连续 ID（0..N-1），天然支持双字母 BGA 球位（AA1/AB2）且零碰撞
        pad_to_id: dict[str, int] = {}
        id_to_pad: list[str] = []
        af_pad_ids: dict[str, list[int]] = {}
        for sig_key, info in self.af_table.items():
            raw_pads = info.get("pad-number", []) if isinstance(info, dict) else []
            ids: list[int] = []
            seen_ids: set[int] = set()
            for p in raw_pads:
                label = _norm_pad_label(p)
                if not label or label == "-":
                    continue
                pid = pad_to_id.get(label)
                if pid is None:
                    pid = len(id_to_pad)
                    pad_to_id[label] = pid
                    id_to_pad.append(label)
                if pid not in seen_ids:
                    seen_ids.add(pid)
                    ids.append(pid)
            af_pad_ids[sig_key] = ids

        used_mask = 0
        used_instances: set[str] = set()
        chosen: list[dict] = []

        # 预建 pad_id -> 规范 GPIO 端口名（用于 AFIO 重映射组筛选）
        id_to_gpio: list[str] = [
            _extract_gpio_port(self.pin_map.get(pad_label, ""))
            for pad_label in id_to_pad
        ]

        def _iter_cand_combos(
            inst_name: str, sig_pairs: list[tuple[str, str]]
        ):
            """枚举单个候选实例的合法 (remap_group_name | None, pad_id_tuple) 组合。"""
            inst_key = inst_name.upper().replace("-", "_")
            groups = self.remap_groups.get(inst_key) if self.pin_map else None

            if not groups or not sig_pairs:
                cands_per_sig: list[list[int]] = []
                for _, af_key in sig_pairs:
                    avail = [
                        pid
                        for pid in af_pad_ids.get(af_key, [])
                        if not (used_mask & (1 << pid))
                    ]
                    if not avail:
                        return
                    cands_per_sig.append(avail)
                for combo in product(*cands_per_sig):
                    if len(set(combo)) == len(combo):
                        yield None, combo
                return

            # AFIO 整组重映射：逐档位枚举，档位内指定的信号必须绑定到对应 GPIO，
            # 未在档位表列出的非重映射固定信号（如 ETH_MDC/USART1_CK）按 af_table 正常取可用脚
            for group_name, sig_gpio_map in groups.items():
                norm_gmap = {
                    k.strip().upper(): v.strip().upper()
                    for k, v in sig_gpio_map.items()
                }
                cands_per_sig = []
                valid_group = True
                for log_sig, af_key in sig_pairs:
                    # 按逻辑信号名或别名查该档位是否限定了目标 GPIO
                    target_gpio = norm_gmap.get(log_sig.upper())
                    if target_gpio is None:
                        for al in aliases.get(log_sig, []) + aliases.get(
                            log_sig.upper(), []
                        ):
                            target_gpio = norm_gmap.get(al.upper())
                            if target_gpio is not None:
                                break

                    if target_gpio is not None:
                        avail = [
                            pid
                            for pid in af_pad_ids.get(af_key, [])
                            if not (used_mask & (1 << pid))
                            and id_to_gpio[pid] == target_gpio
                        ]
                    else:
                        avail = [
                            pid
                            for pid in af_pad_ids.get(af_key, [])
                            if not (used_mask & (1 << pid))
                        ]
                    if not avail:
                        valid_group = False
                        break
                    cands_per_sig.append(avail)

                if not valid_group:
                    continue
                for combo in product(*cands_per_sig):
                    if len(set(combo)) == len(combo):
                        yield group_name, combo

        def backtrack(idx: int) -> bool:
            nonlocal used_mask
            if idx == len(sorted_instances):
                return True

            entry = sorted_instances[idx]
            for cand in entry["candidates"]:
                inst_name = cand["inst_name"]
                if inst_name in used_instances:
                    continue

                sig_pairs = cand["signals"]
                used_instances.add(inst_name)
                for remap_name, combo in _iter_cand_combos(inst_name, sig_pairs):
                    for pid in combo:
                        used_mask |= 1 << pid
                    rec: dict = {
                        "inst_name": inst_name,
                        "ptype": cand["ptype"],
                        "pins": [
                            (log_sig, id_to_pad[pid], af_key)
                            for (log_sig, af_key), pid in zip(sig_pairs, combo)
                        ],
                    }
                    if remap_name is not None:
                        rec["remap"] = remap_name
                    chosen.append(rec)
                    if backtrack(idx + 1):
                        return True
                    chosen.pop()
                    for pid in combo:
                        used_mask &= ~(1 << pid)
                used_instances.discard(inst_name)
            return False

        if backtrack(0):
            return chosen

        self.last_diagnostics.append(
            "所有单个外设均存在候选引脚，但在同时分配时发生物理引脚冲突。"
        )
        if self.remap_groups and self.pin_map:
            # 补充受 AFIO 整组重映射约束的外设及其在本封装下的可用档位，辅助定位冲突
            afio_notes: list[str] = []
            for entry in sorted_instances:
                for cand in entry["candidates"]:
                    ik = cand["inst_name"].upper().replace("-", "_")
                    if ik in self.remap_groups:
                        avail_grps = sorted(
                            {
                                g
                                for g, _ in _iter_cand_combos(
                                    cand["inst_name"], cand["signals"]
                                )
                                if g is not None
                            }
                        )
                        grp_txt = "/".join(avail_grps) if avail_grps else "无完整档位"
                        afio_notes.append(f"{cand['inst_name']}[{grp_txt}]")
            if afio_notes:
                self.last_diagnostics.append(
                    "AFIO 整组重映射约束生效（禁止跨档混搭），相关可用档位: "
                    + ", ".join(afio_notes)
                )
        return None


def build_af_table(
    json_path: str, package: str
) -> tuple[dict, dict, str, str | None]:
    """
    加载引脚复用表并返回 (af_table, pin_map, matched_pkg, note)。
    封装不存在时抛出 ValueError 并列出全部可用封装。
    """
    json_object = _load_json(json_path, "--pin-table")
    matched_pkg = None
    note = None

    if package in json_object:
        matched_pkg = package
    else:
        # 容错：检查去空格大小写不敏感是否唯一命中（如 'LQFP64' -> 'LQFP 64'）
        target_norm = re.sub(r"\s+", "", package).upper()
        fuzzy = [
            k for k in json_object if re.sub(r"\s+", "", k).upper() == target_norm
        ]
        if len(fuzzy) == 1:
            matched_pkg = fuzzy[0]
            note = f'提示: 请求封装 "{package}" 已按空白归一化匹配到实际键名 "{matched_pkg}"'

    if matched_pkg is None:
        avail = ", ".join(json_object.keys()) if json_object else "(空)"
        raise ValueError(
            f'封装 "{package}" 在 "{json_path}" 中不存在。可用封装: {avail}'
        )

    package_object = json_object[matched_pkg]
    if not isinstance(package_object, dict) or "peripheral_table" not in package_object:
        raise ValueError(f'封装 "{matched_pkg}" 缺少 peripheral_table 字段')

    af = package_object["peripheral_table"]
    pin_map = package_object.get("pin_map", {})
    return af, pin_map, matched_pkg, note


def search(
    pin_table_path: str,
    package: str,
    requirements: list[str],
    peri_def_path: str | None = None,
    alias_path: str | None = None,
    remap_groups_path: str | None = None,
    use_remap_groups: bool = True,
) -> list[dict] | None:
    """Python API：返回求解结果列表或 None。"""
    pdef_path = peri_def_path or os.path.join(_SCRIPT_DIR, "peri_def.json")
    peri_def = _load_json(pdef_path, "--peri-def")
    alias_map = _load_json(alias_path, "--alias") if alias_path else None
    af_table, pin_map, _, _ = build_af_table(pin_table_path, package)
    if not use_remap_groups:
        remap_groups = None
    elif remap_groups_path:
        remap_groups = _load_json(remap_groups_path, "--remap-groups")
    else:
        remap_groups = _detect_default_remap_groups(pin_table_path)
    return PinMapper(
        af_table, peri_def, pin_map=pin_map, remap_groups=remap_groups
    ).solve(requirements, alias_map)


def _display_func_name(log_sig: str, af_key: str, af_table: dict) -> str:
    """格式化显示信号名（保留原表 actual 信息并去除冗余前缀）。"""
    info = af_table.get(af_key, {})
    actual = info.get("actual") if isinstance(info, dict) else None
    key_for_unpack = actual if actual else af_key
    unpacked = unpack_signal_name(key_for_unpack)
    if unpacked is not None:
        return unpacked[2]
    return log_sig


def main(argv: list[str] | None = None) -> int:
    # 兼容把 --peri-def 放在子命令之前或之后（使用 SUPPRESS 防止子解析器覆盖顶层值）
    shared_pdef = argparse.ArgumentParser(add_help=False)
    shared_pdef.add_argument(
        "--peri-def",
        default=argparse.SUPPRESS,
        help="外设变种定义文件 (默认 scripts/peri_def.json)",
    )

    parser = argparse.ArgumentParser(
        prog="find_pins.py",
        description="MCU 外设引脚分配求解器",
        parents=[shared_pdef],
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    sp_list = subparsers.add_parser(
        "list",
        parents=[shared_pdef],
        help="打印外设（及变种）信号列表",
    )
    sp_list.add_argument("--json", action="store_true", help="以 JSON 格式输出")

    sp_pkg = subparsers.add_parser(
        "packages",
        help="列出引脚表 JSON 中包含的所有封装名及规模",
    )
    sp_pkg.add_argument("--pin-table", required=True, help="引脚定义 JSON 文件")
    sp_pkg.add_argument("--json", action="store_true", help="以 JSON 格式输出")

    sp_search = subparsers.add_parser(
        "search",
        parents=[shared_pdef],
        help="搜索引脚分配方案",
    )
    sp_search.add_argument("--package", required=True, help="封装类型（如 LQFP64）")
    sp_search.add_argument("--pin-table", required=True, help="引脚定义 JSON 文件")
    sp_search.add_argument("--alias", help="自定义信号别名映射 JSON 文件，可选")
    sp_search.add_argument(
        "--remap-groups",
        help="AFIO 整组重映射定义 JSON（F1/E1/A1 系列默认自动加载 scripts/f1_remap_groups.json）",
    )
    sp_search.add_argument(
        "--no-remap-groups",
        action="store_true",
        help="禁用 AFIO 整组重映射约束（仅用于调试对比）",
    )
    sp_search.add_argument("--json", action="store_true", help="以 JSON 格式输出")
    sp_search.add_argument(
        "requirements",
        nargs="*",
        metavar="PERIPH",
        help='外设需求列表，如: USART1 "SPI1(with NSS)" I2C1',
    )

    args = parser.parse_args(argv)

    if args.command == "packages":
        try:
            data = _load_json(args.pin_table, "--pin-table")
        except ValueError as exc:
            print(f"错误: {exc}", file=sys.stderr)
            return 2
        summary = []
        for pkg_name, pkg_obj in data.items():
            pin_cnt = len(pkg_obj.get("pin_map", {})) if isinstance(pkg_obj, dict) else 0
            sig_cnt = (
                len(pkg_obj.get("peripheral_table", {}))
                if isinstance(pkg_obj, dict)
                else 0
            )
            summary.append(
                {"package": pkg_name, "pins": pin_cnt, "signals": sig_cnt}
            )
        if args.json:
            print(json.dumps(summary, ensure_ascii=False, indent=2))
        else:
            print(f"引脚表 {args.pin_table} 包含 {len(summary)} 种封装：")
            for item in summary:
                print(
                    f"  - {item['package']!r} (引脚数: {item['pins']}, 复用信号数: {item['signals']})"
                )
        return 0

    peri_def_path = getattr(args, "peri_def", None) or os.path.join(
        _SCRIPT_DIR, "peri_def.json"
    )
    try:
        peri_def = _load_json(peri_def_path, "--peri-def")
    except ValueError as exc:
        print(f"错误: {exc}", file=sys.stderr)
        return 2

    if args.command == "list":
        if args.json:
            print(json.dumps(peri_def, ensure_ascii=False, indent=2))
            return 0
        for ptype in sorted(peri_def):
            variants = peri_def[ptype]
            force = variants.get("force_", [])
            print(f"{ptype}:")
            if force:
                print(f"  force_: {', '.join(force)}")
            for vname, sigs in variants.items():
                if vname == "force_":
                    continue
                sig_text = ", ".join(sigs) if sigs else "(不占用引脚)"
                print(f"  {vname}: {sig_text}")
        print()
        return 0

    if args.command == "search":
        if not args.requirements:
            print(
                "错误: 请指定至少一个外设需求。示例:\n"
                '  python -X utf8 find_pins.py search --pin-table data/APM32F427.json --package LQFP64 USART1 "SPI1(with NSS)" I2C1\n'
                "使用 `python -X utf8 find_pins.py list` 查看可选外设及变种。",
                file=sys.stderr,
            )
            return 2

        try:
            alias_map = _load_json(args.alias, "--alias") if args.alias else None
            af_table, pin_map, matched_pkg, note = build_af_table(
                args.pin_table, args.package
            )
            if note:
                print(note, file=sys.stderr)
            if args.no_remap_groups:
                remap_groups = None
            elif args.remap_groups:
                remap_groups = _load_json(args.remap_groups, "--remap-groups")
            else:
                remap_groups = _detect_default_remap_groups(args.pin_table)
            mapper = PinMapper(
                af_table, peri_def, pin_map=pin_map, remap_groups=remap_groups
            )
            result = mapper.solve(args.requirements, alias_map)
        except ValueError as exc:
            print(f"错误: {exc}", file=sys.stderr)
            return 2

        if result:
            if args.json:
                assignments = []
                for item in result:
                    rec_out: dict = {
                        "instance": item["inst_name"],
                        "type": item["ptype"],
                    }
                    if "remap" in item:
                        rec_out["remap"] = item["remap"]
                    rec_out["pins"] = [
                        {
                            "signal": _display_func_name(
                                log_sig, af_key, mapper.af_table
                            ),
                            "af_key": af_key,
                            "pad": pad_label,
                            "gpio": pin_map.get(pad_label, ""),
                        }
                        for log_sig, pad_label, af_key in item["pins"]
                    ]
                    assignments.append(rec_out)
                payload = {
                    "status": "ok",
                    "package": matched_pkg,
                    "assignments": assignments,
                }
                print(json.dumps(payload, ensure_ascii=False, indent=2))
                return 0

            print(f"查找成功（封装: {matched_pkg}），分配方案：\n")
            for item in result:
                lines = [
                    _format_pin(
                        _display_func_name(log_sig, af_key, mapper.af_table),
                        pad_label,
                        pin_map,
                    )
                    for log_sig, pad_label, af_key in item["pins"]
                ] or ["(不占用引脚)"]
                joined = "\n  - ".join(lines)
                remap_tag = f" [AFIO: {item['remap']}]" if "remap" in item else ""
                print(f"* {item['inst_name']}{remap_tag}\n  - {joined}")
            return 0

        if args.json:
            print(
                json.dumps(
                    {
                        "status": "unsat",
                        "package": matched_pkg,
                        "diagnostics": mapper.last_diagnostics,
                    },
                    ensure_ascii=False,
                    indent=2,
                )
            )
        else:
            print(f"无解：在封装 {matched_pkg} 下，无法同时满足所有外设需求。")
            for msg in mapper.last_diagnostics:
                print(f"  原因: {msg}")
            print(
                "  建议: 逐个外设测试或二分缩小范围定位冲突；将固定实例改为灵活实例（如 USART2 -> USART），或更换更大封装。"
            )
        return 1

    return 2


if __name__ == "__main__":
    sys.exit(main())
