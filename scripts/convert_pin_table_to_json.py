#!/usr/bin/env python3
# Copyright (c) 2026 Quincy.W
# SPDX-License-Identifier: MIT

"""将 Excel (.xlsx/.xlsm) MCU 引脚复用表转换为 find_pins.py 可用的 JSON 格式。

工作簿要求：
    - 仅支持 .xlsx / .xlsm 格式（依赖第三方库 openpyxl）；不支持旧版二进制 .xls 或 .csv
    - 工作表名须包含 "_OK"（不区分大小写，表示已审核通过）；其余工作表自动跳过
    - 每张通过审核的工作表输出一份独立 JSON，文件名去除 "_OK" 后缀（同前缀多版本不会互相覆盖）

工作表列结构要求：
    - 名称列（列名含 "名称" 或 "NAME"）
    - 类型列（列名含 "类型" 或 "TYPE"；以 "I/O" 开头如 "I/O"、"I/O (FT)" 均纳入外设复用）
    - 功能列（列名含 "功能"、"FUNCTION" 或 "REMAP"）
    - 封装列（列名以 BGA/LQFP/QFN/SOP/TFBGA/TSSOP/UFBGA/WLCSP 开头，可多列）

用法：
    python -X utf8 convert_pin_table_to_json.py --dest <输出目录> <xlsx文件路径>
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import re
import sys
import tempfile

# 确保从任意工作目录运行都能导入同目录模块
_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

from normalization_signal import normalization

# 封装名称前缀
PACKAGE_NAME_PREFIX = (
    "BGA",
    "LQFP",
    "QFN",
    "SOP",
    "TFBGA",
    "TSSOP",
    "UFBGA",
    "WLCSP",
)


def _clean_text(val: object) -> str:
    if val is None:
        return ""
    return re.sub(r"\s+", " ", str(val)).strip()


def _is_io_pin(pin_type: str) -> bool:
    t = pin_type.strip().upper()
    return t == "I/O" or t.startswith("I/O ") or t.startswith("I/O(")


def _sheet_to_basename(sheet_name: str, used_names: set[str]) -> str:
    """将审核通过的 sheet 名映射为唯一 JSON 基名，避免同前缀多版本静默覆盖。"""
    # 去掉尾部的 _OK（保留版本等区分标识，如 TESTMCU_V1_OK -> TESTMCU_V1）
    stem = re.sub(r"_OK$", "", sheet_name.strip(), flags=re.IGNORECASE)
    if not stem:
        stem = sheet_name.strip()
    # 清理非法文件名字符
    stem = re.sub(r'[<>:"/\\|?*]+', "_", stem)
    candidate = stem
    idx = 2
    while candidate.lower() in used_names:
        candidate = f"{stem}_{idx}"
        idx += 1
    used_names.add(candidate.lower())
    return f"{candidate}.json"


def build_pin_table(
    csv_path: str,
    pin_name_columon_title: str | None = None,
    pin_type_columon_title: str | None = None,
    delimiter: str = ",",
    encoding: str = "utf-8-sig",
) -> dict:
    """解析临时 CSV 为 {package: {pin_map: ..., peripheral_table: ...}}。"""
    col_name_func: list[str] = []
    col_name_package: list[str] = []
    spec: dict = {}

    with open(csv_path, encoding=encoding) as f:
        reader = csv.DictReader(f, delimiter=delimiter)
        if reader.fieldnames is None:
            raise ValueError("工作表为空，缺少表头行")

        fieldnames = [x for x in reader.fieldnames if x and x.strip()]

        if pin_name_columon_title is None:
            for name in fieldnames:
                if "名称" in name or "NAME" in name.upper():
                    pin_name_columon_title = name
                    fieldnames.remove(name)
                    break

        if pin_type_columon_title is None:
            for name in fieldnames:
                if "类型" in name or "TYPE" in name.upper():
                    pin_type_columon_title = name
                    fieldnames.remove(name)
                    break

        if not pin_name_columon_title or not pin_type_columon_title:
            raise ValueError(
                '缺少必要表头列：必须同时包含 "名称/NAME" 列和 "类型/TYPE" 列'
            )

        for name in fieldnames:
            nu = name.upper()
            if "功能" in name or "FUNCTION" in nu or "REMAP" in nu:
                col_name_func.append(name)

        for name in fieldnames:
            name_ = name.strip()
            for p in PACKAGE_NAME_PREFIX:
                if name_.upper().startswith(p):
                    col_name_package.append(name)
                    spec[name_] = {
                        "pin_map": {},
                        "peripheral_table": {},
                    }
                    break

        if not col_name_package:
            raise ValueError(
                f"未找到封装列（列名需以 {', '.join(PACKAGE_NAME_PREFIX)} 开头）"
            )
        if not col_name_func:
            raise ValueError('未找到功能列（列名需含 "功能"/"FUNCTION"/"REMAP"）')

        if "Structure" in fieldnames:
            fieldnames.remove("Structure")

        for name in col_name_func + col_name_package:
            if name in fieldnames:
                fieldnames.remove(name)

        if fieldnames:
            print(f"! 未处理列: {','.join(fieldnames)}")

        for row in reader:
            pin_name = _clean_text(row.get(pin_name_columon_title))
            pin_type = _clean_text(row.get(pin_type_columon_title))
            func_parts = [_clean_text(row.get(c)) for c in col_name_func]
            func_text = ",".join(p for p in func_parts if p)
            functions = [
                _clean_text(item)
                for item in func_text.split(",")
                if _clean_text(item) not in ("", "-")
            ]

            for package_col in col_name_package:
                pkg_key = package_col.strip()
                pin_num = _clean_text(row.get(package_col))
                if not pin_num or pin_num == "-":
                    continue

                spec[pkg_key]["pin_map"][pin_num] = pin_name

                if not _is_io_pin(pin_type):
                    continue

                for func in functions:
                    if func == "EVENTOUT":
                        continue

                    res = normalization(func)
                    actual_name = ""

                    if res is None:
                        pin_func = func
                    else:
                        peri_name, peri_index, signal_name = res
                        if signal_name == peri_name and not peri_index:
                            pin_func = peri_name
                        else:
                            pin_func = f"{peri_name}{peri_index}_{signal_name}"
                        actual_name = func

                    ptable = spec[pkg_key]["peripheral_table"]
                    if pin_func in ptable:
                        # pad-number 保序去重，避免重复引脚污染
                        if pin_num not in ptable[pin_func]["pad-number"]:
                            ptable[pin_func]["pad-number"].append(pin_num)
                    else:
                        obj: dict = {}
                        if actual_name:
                            obj["actual"] = actual_name
                        obj["pad-number"] = [pin_num]
                        ptable[pin_func] = obj

    return spec


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="convert_pin_table_to_json.py",
        description="将 Excel (.xlsx/.xlsm) 引脚表转换为 JSON 格式",
    )
    parser.add_argument("--dest", required=True, help="JSON 输出目录路径")
    parser.add_argument("filepath", help="Excel (.xlsx/.xlsm) 文件路径")
    args = parser.parse_args(argv)

    # 先校验输入文件与格式，再创建目标目录（避免失败时留下空目录）
    if not os.path.isfile(args.filepath):
        print(f'错误: 输入文件 "{args.filepath}" 不存在', file=sys.stderr)
        return 2

    _, ext_ = os.path.splitext(args.filepath)
    ext_low = ext_.lower()
    if ext_low not in (".xlsx", ".xlsm"):
        hint = (
            "（旧版二进制 .xls 不受 openpyxl 支持，请先用 Excel/LibreOffice 另存为 .xlsx）"
            if ext_low == ".xls"
            else "（仅支持 .xlsx / .xlsm 格式）"
        )
        print(f'错误: 不支持的文件格式 "{ext_ or "(无扩展名)"}" {hint}', file=sys.stderr)
        return 2

    if os.path.isfile(args.dest):
        print(f'错误: 输出路径 "{args.dest}" 是文件而非目录，请重新指定', file=sys.stderr)
        return 2

    try:
        from openpyxl import load_workbook
        from openpyxl.utils.exceptions import InvalidFileException
    except ImportError:
        print(
            "错误: 缺少第三方依赖 openpyxl，请先执行 `pip install openpyxl`。",
            file=sys.stderr,
        )
        return 2

    try:
        wb = load_workbook(args.filepath, data_only=True)
    except (InvalidFileException, OSError, Exception) as exc:
        print(f'错误: 无法加载 Excel 文件 "{args.filepath}": {exc}', file=sys.stderr)
        return 2

    if not os.path.exists(args.dest):
        print(f'输出目录 "{args.dest}" 不存在，已自动创建')
        os.makedirs(args.dest, exist_ok=True)

    used_names: set[str] = set()
    exported_count = 0

    with tempfile.TemporaryDirectory(prefix="mcu-pin-config-") as temp_dir:
        for sheet_name in wb.sheetnames:
            su = sheet_name.upper()
            if "SUMMARY" in su or "INDEX" in su:
                continue

            if "_OK" not in su:
                print(f"未审核的 sheet: {sheet_name}，已跳过")
                continue

            file_basename = _sheet_to_basename(sheet_name, used_names)
            tmp_filename = os.path.join(temp_dir, file_basename)
            sheet = wb[sheet_name]

            with open(tmp_filename, "w", newline="", encoding="utf-8-sig") as f:
                writer = csv.writer(f)
                for row in sheet.iter_rows(values_only=True):
                    writer.writerow(["" if c is None else c for c in row])

            try:
                json_object = build_pin_table(tmp_filename)
            except ValueError as exc:
                print(f'错误: sheet "{sheet_name}" 解析失败: {exc}', file=sys.stderr)
                return 2

            output_filepath = os.path.join(args.dest, file_basename)
            if os.path.exists(output_filepath):
                print(f"提示: 覆盖已有输出文件 {output_filepath}")
            with open(output_filepath, "w", encoding="utf-8") as f:
                json.dump(json_object, f, indent=2, ensure_ascii=False)
            print(f"文件已输出: {output_filepath}")
            exported_count += 1

    if exported_count == 0:
        print(
            '错误: 工作簿中没有包含 "_OK" 后缀的已审核工作表，未生成任何 JSON 文件。',
            file=sys.stderr,
        )
        return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())
