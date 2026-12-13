#!/usr/bin/env python3
"""本地自测：正常路径、变更路径、异常路径三组，全部合成数据。

用法：
  python checks/selfcheck.py [workdir]

在临时目录内生成合成输入 → 调用 run.py → 断言产物与反算结果 → 汇总。
不访问外部正式案例，不伪造正式得分。
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from typing import Any

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUN = os.path.join(ROOT, "run.py")

# 在 Windows 上强制 stdout 用 UTF-8，避免中文字符串在终端显示为乱码
if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

PASS = 0
FAIL = 0
LOG: list[str] = []


def log(msg: str) -> None:
    LOG.append(msg)
    print(msg)


def run_cmd(args: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, RUN] + args, capture_output=True, text=True, encoding="utf-8", errors="replace")


def assert_true(cond: bool, label: str) -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        log(f"  PASS  {label}")
    else:
        FAIL += 1
        log(f"  FAIL  {label}")


def write(path: str, text: str) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)


def read_json(path: str) -> Any:
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def parse_svg_layers(svg_path: str) -> dict[str, int]:
    root = ET.parse(svg_path).getroot()
    layers: dict[str, int] = {}
    for g in root.iter():
        gid = g.get("id", "")
        if gid.startswith("svc-"):
            layers[gid] = layers.get(gid, 0) + 1
    return layers


# ---------- 1. 正常路径：零/负/空/乱序系列/单位倍率 ----------
def case_normal(base: str) -> None:
    log("== 正常路径：零值、负值、空值、乱序系列、单位倍率 ==")
    ind = os.path.join(base, "normal", "input")
    out = os.path.join(base, "normal", "output")
    write(os.path.join(ind, "data.csv"),
          "Group,Ctrl,Drug,SE_Ctrl,SE_Drug\n"
          "Vehicle,3.2,2.8,0.4,0.3\n"
          "Low,0.0,-1.5,0.0,0.5\n"
          "Mid,5.7,,0.8,\n"
          "High,-2.1,6.3,0.6,0.7\n")
    spec = {
        "chart_type": "bar_grouped",
        "title": "分组柱状图自测",
        "category_col": "Group",
        "category_order": ["Vehicle", "Low", "Mid", "High"],
        "series": [
            {"id": "ctrl", "label": "对照组", "value_col": "Ctrl", "error": {"column": "SE_Ctrl", "meaning": "sem", "note": "mean±SEM"}, "order": 0},
            {"id": "drug", "label": "给药组", "value_col": "Drug", "error": {"column": "SE_Drug", "meaning": "sem", "note": "mean±SEM"}, "order": 1},
        ],
        "x": {"label": "分组"},
        "y": {"label": "相对表达量", "unit": "a.u.", "unit_multiplier": 10.0, "scale": "linear"},
        "significance": [{"label": "*", "between": ["Low", "High"], "source": "材料注明 P<0.05（示例）"}],
        "style": {"width_px": 1600, "height_px": 1000, "dpi": 300},
        "table_ref": "data.csv",
        "source_note": "合成自测：零值、负值、空值、乱序系列、y 单位倍率 10",
    }
    write(os.path.join(ind, "chart_spec.json"), json.dumps(spec, ensure_ascii=False))
    r = run_cmd(["--input", ind, "--output", out, "--work", os.path.join(base, "normal", "work"), "--case-id", "synt-01"])
    assert_true(r.returncode == 0, f"正常路径退出码 0（实际 {r.returncode}）")
    assert_true(os.path.exists(os.path.join(out, "result.json")), "result.json 存在")
    res = read_json(os.path.join(out, "result.json"))
    assert_true(res["status"] == "ok", f"status==ok（实际 {res.get('status')}）")
    assert_true(res["case_id"] == "synt-01", "case_id 保留")
    assert_true(os.path.exists(os.path.join(out, "chart.svg")), "SVG 存在")
    assert_true(os.path.exists(os.path.join(out, "chart.png")), "PNG 存在")
    assert_true(os.path.exists(os.path.join(out, "chart.pdf")), "PDF 存在")
    layers = parse_svg_layers(os.path.join(out, "chart.svg"))
    for want in ["svc-metadata", "svc-background", "svc-grid", "svc-axes", "svc-errors", "svc-legend"]:
        assert_true(want in layers, f"SVG 分层含 {want}")
    assert_true(res["result"]["verify"]["ok"] is True, "反算校验通过")
    # 空值不绘制图元：Drug@Mid 应缺失
    mapping = read_json(os.path.join(out, "chart.mapping.json"))
    missing = [m for m in mapping["missing"] if m.get("category") == "Mid" and m.get("series") == "drug"]
    assert_true(len(missing) == 1, "空值 Drug@Mid 被记录为缺失且无图元")
    # 单位倍率：反算值应回到源值（已回除 10）
    pts = res["result"]["verify"]["points"]
    vehicle_ctrl = [p for p in pts if p["category"] == "Vehicle" and p["series_id"] == "ctrl"]
    assert_true(vehicle_ctrl and abs(vehicle_ctrl[0]["reversed_value"] - 3.2) < 0.5, "单位倍率反算回到源值 3.2")


# ---------- 2. 变更路径：改值重绘 / 改配色数值不变 ----------
def case_edit(base: str) -> None:
    log("== 变更路径：改值重绘反算 + 改配色数值不变 ==")
    ind = os.path.join(base, "edit", "input")
    out_edit = os.path.join(base, "edit", "output_edit")
    out_color = os.path.join(base, "edit", "output_color")
    write(os.path.join(ind, "data.csv"),
          "Group,Ctrl\nVehicle,3.2\nLow,1.5\nMid,5.7\nHigh,4.0\n")
    spec = {
        "chart_type": "bar",
        "title": "单系列柱状图",
        "category_col": "Group",
        "category_order": ["Vehicle", "Low", "Mid", "High"],
        "value_col": "Ctrl",
        "x": {"label": "分组"},
        "y": {"label": "浓度", "unit": "mg/L", "unit_multiplier": 1.0, "scale": "linear"},
        "style": {"width_px": 1400, "height_px": 900, "dpi": 200},
        "table_ref": "data.csv",
    }
    write(os.path.join(ind, "chart_spec.json"), json.dumps(spec, ensure_ascii=False))
    edits = {"values": [{"row": 3, "col": "Ctrl", "to": 9.9}]}
    write(os.path.join(ind, "edits.json"), json.dumps(edits, ensure_ascii=False))
    r = run_cmd(["--input", ind, "--output", out_edit, "--work", os.path.join(base, "edit", "work_edit"),
                 "--case-id", "synt-02", "--edit-values", os.path.join(ind, "edits.json")])
    assert_true(r.returncode == 0, f"改值路径退出码 0（实际 {r.returncode}）")
    res = read_json(os.path.join(out_edit, "result.json"))
    assert_true(res["status"] == "ok", f"改值后 status==ok（实际 {res.get('status')}）")
    low_pt = [p for p in res["result"]["verify"]["points"] if p["category"] == "Low"]
    assert_true(low_pt and abs(low_pt[0]["reversed_value"] - 9.9) < 0.5, "改值后反算值==9.9")
    assert_true(os.path.exists(os.path.join(base, "edit", "work_edit", "table_edited.csv")), "修改版表格保留")

    recolor = {"colors": {"s1": "#00aa00"}}
    write(os.path.join(ind, "recolor.json"), json.dumps(recolor, ensure_ascii=False))
    r2 = run_cmd(["--input", ind, "--output", out_color, "--work", os.path.join(base, "edit", "work_color"),
                  "--case-id", "synt-02", "--recolor", os.path.join(ind, "recolor.json")])
    assert_true(r2.returncode == 0, f"改色路径退出码 0（实际 {r2.returncode}）")
    res2 = read_json(os.path.join(out_color, "result.json"))
    assert_true(res2["status"] == "ok", f"改色后 status==ok（实际 {res2.get('status')}）")
    assert_true(res2["result"]["verify"]["ok"] is True, "改配色未改变数值（反算比对通过）")
    svg_new = open(os.path.join(out_color, "chart.svg"), encoding="utf-8").read()
    assert_true('fill="#00aa00"' in svg_new, "改色后 SVG 使用新颜色")


# ---------- 3. 异常路径：缺列 / 缺文件 / 空表 / 坏规格 ----------
def case_error(base: str) -> None:
    log("== 异常路径：缺列、缺文件、空表、坏规格 ==")
    # 3a 缺值列
    ind = os.path.join(base, "err_missing_col", "input")
    out = os.path.join(base, "err_missing_col", "output")
    write(os.path.join(ind, "data.csv"), "Group,Other\nA,1\nB,2\n")
    write(os.path.join(ind, "chart_spec.json"), json.dumps({
        "chart_type": "bar", "category_col": "Group", "category_order": ["A", "B"],
        "value_col": "MissingCol", "y": {"label": "y"}, "table_ref": "data.csv"}))
    r = run_cmd(["--input", ind, "--output", out, "--work", os.path.join(base, "err_missing_col", "work"), "--case-id", "synt-03a"])
    assert_true(r.returncode != 0, "缺值列时退出码非 0")
    assert_true(os.path.exists(os.path.join(out, "result.json")), "缺值列仍写 result.json")

    # 3b 缺数据文件（仅有规格）
    ind2 = os.path.join(base, "err_no_table", "input")
    out2 = os.path.join(base, "err_no_table", "output")
    write(os.path.join(ind2, "chart_spec.json"), json.dumps({
        "chart_type": "bar", "category_col": "G", "value_col": "V", "y": {"label": "y"}}))
    r2 = run_cmd(["--input", ind2, "--output", out2, "--work", os.path.join(base, "err_no_table", "work"), "--case-id", "synt-03b"])
    assert_true(r2.returncode == 2, "缺数据文件时退出码 2")
    assert_true(read_json(os.path.join(out2, "result.json"))["status"] == "blocked", "缺数据文件 status==blocked")

    # 3c 空表
    ind3 = os.path.join(base, "err_empty", "input")
    out3 = os.path.join(base, "err_empty", "output")
    write(os.path.join(ind3, "data.csv"), "Group,Value\n")
    write(os.path.join(ind3, "chart_spec.json"), json.dumps({
        "chart_type": "bar", "category_col": "Group", "value_col": "Value", "y": {"label": "y"}, "table_ref": "data.csv"}))
    r3 = run_cmd(["--input", ind3, "--output", out3, "--work", os.path.join(base, "err_empty", "work"), "--case-id", "synt-03c"])
    assert_true(r3.returncode != 0, "空表退出码非 0")
    assert_true(read_json(os.path.join(out3, "result.json"))["status"] == "failed", "空表 status==failed")

    # 3d 坏规格 JSON
    ind4 = os.path.join(base, "err_bad_spec", "input")
    out4 = os.path.join(base, "err_bad_spec", "output")
    write(os.path.join(ind4, "chart_spec.json"), "{ not valid json")
    r4 = run_cmd(["--input", ind4, "--output", out4, "--work", os.path.join(base, "err_bad_spec", "work"), "--case-id", "synt-03d"])
    assert_true(r4.returncode != 0, "坏规格退出码非 0")


def main() -> int:
    base = sys.argv[1] if len(sys.argv) > 1 else tempfile.mkdtemp(prefix="svc_selfcheck_")
    if os.path.exists(base) and os.path.abspath(base) != tempfile.gettempdir():
        shutil.rmtree(base, ignore_errors=True)
    os.makedirs(base, exist_ok=True)
    log(f"自测工作目录：{base}")
    case_normal(base)
    case_edit(base)
    case_error(base)
    log("")
    log(f"==== 自测汇总：PASS={PASS} FAIL={FAIL} ====")
    summary = {"pass": PASS, "fail": FAIL, "log": LOG, "workdir": base}
    write(os.path.join(base, "selfcheck_summary.json"), json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
