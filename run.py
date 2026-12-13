#!/usr/bin/env python3
"""source_value_chart 运行入口。

从输入目录读取 chart_spec.json + 数据表（或由 Agent 按 SKILL.md 生成规格），
走完“读表 → 建映射 → 绘制分层 SVG → 导出 PNG/PDF → 反算校验 → 写结果”。

用法（见 SKILL.md 与 SUBMISSION.md）：
  python run.py --input <in_dir> --output <out_dir> [--work <dir>]
  python run.py --input <in_dir> --output <out_dir> --recolor recolor.json
  python run.py --input <in_dir> --output <out_dir> --edit-values edits.json

环境变量 SVC_INPUT / SVC_OUTPUT / SVC_WORK 可覆盖默认 /input、/app/output、
/app/work，便于本地自测。
"""

from __future__ import annotations

import argparse
import copy
import json
import os
import sys
from typing import Any, Optional

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from svc.exporters import export_all
from svc.fonts import set_style_fonts
from svc.mapping import ChartData
from svc.provenance import FileVersion, TransformationLog
from svc.result import (
    build_result,
    file_entry,
    write_provenance,
    write_result_json,
)
from svc.spec import ChartSpec, ErrorSpec, load_spec, save_spec
from svc.svgbuild import SvgBuilder
from svc.tableio import read_table
from svc.verify import verify_svg, verify_style_only


def _dir_from_env(name: str, default: str) -> str:
    env = os.environ.get(name)
    return env if env else default


def discover_files(in_dir: str) -> dict[str, Any]:
    """发现输入材料：case.json、task.md、chart_spec、表格文件。"""
    out: dict[str, Any] = {"case": None, "task": None, "spec": None, "tables": []}
    if not os.path.isdir(in_dir):
        return out
    for fn in os.listdir(in_dir):
        p = os.path.join(in_dir, fn)
        if not os.path.isfile(p):
            continue
        low = fn.lower()
        if low == "case.json":
            out["case"] = p
        elif low == "task.md":
            out["task"] = p
        elif low in ("chart_spec.json", "chart-spec.json", "chart_spec"):
            out["spec"] = p
        elif low.endswith((".csv", ".tsv", ".txt", ".xlsx", ".xls")):
            out["tables"].append(p)
    return out


def read_case_meta(case_path: Optional[str]) -> tuple[str, dict[str, Any]]:
    case_id = "unknown"
    contract: dict[str, Any] = {}
    if case_path and os.path.exists(case_path):
        try:
            with open(case_path, "r", encoding="utf-8") as fh:
                case = json.load(fh)
            if isinstance(case, dict):
                case_id = str(case.get("case_id") or case.get("id") or "unknown")
                contract = case.get("output_contract") or {}
        except Exception:
            pass
    return case_id, contract


def load_edits(path: str) -> dict[str, Any]:
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def apply_value_edits(spec: ChartSpec, table_path: str, edits: dict[str, Any], work_dir: str, log: TransformationLog) -> str:
    """按 edits 修改源表值，另存为修改版表格，返回新表路径。

    edits 形如 {"values": [{"row": <源行号>, "col": "<列名>", "to": <值>}]}。
    仅改写指定单元格，保留版本链：原表不变，新表为修改版。
    """
    import csv

    os.makedirs(work_dir, exist_ok=True)
    with open(table_path, "r", encoding="utf-8") as fh:
        text = fh.read()
    # 极简改写：按行号定位（1 起，含表头），按列名定位列
    lines = text.splitlines()
    header = lines[0]
    delim = "\t" if "\t" in header else ("," if "," in header else ";")
    reader = csv.reader(lines, delimiter=delim)
    rows = [r for r in reader]
    header_cols = rows[0]
    for edit in edits.get("values", []):
        r = int(edit["row"]) - 1  # 转为 0 起（含表头）
        cname = edit["col"]
        if cname not in header_cols:
            raise KeyError(f"编辑列不存在: {cname}")
        ci = header_cols.index(cname)
        if r < 1 or r >= len(rows):
            raise IndexError(f"编辑行号越界: {edit['row']}")
        old = rows[r][ci] if ci < len(rows[r]) else None
        rows[r][ci] = str(edit["to"])
        log.add("edit-value", f"改值 {cname}@{edit['row']}: {old} → {edit['to']}",
                params={"row": edit["row"], "col": cname, "from": old, "to": edit["to"]})
    out_path = os.path.join(work_dir, "table_edited.csv")
    import io

    buf = io.StringIO()
    w = csv.writer(buf, delimiter=delim)
    for r in rows:
        w.writerow(r)
    with open(out_path, "w", encoding="utf-8", newline="") as fh:
        fh.write(buf.getvalue())
    log.add("write-table", "写出修改版表格", outputs=[out_path], params={"edit_count": len(edits.get("values", []))})
    return out_path


def normalize_series(spec: ChartSpec) -> ChartSpec:
    """把 value_col 单系列规格补成一个显式 SeriesSpec，便于改色/复用。"""
    if not spec.series and spec.value_col:
        from svc.spec import SeriesSpec

        spec = copy.deepcopy(spec)
        spec.series = [SeriesSpec(id="s1", label=spec.value_col, value_col=spec.value_col)]
    return spec


def apply_recolor(spec: ChartSpec, recolor: dict[str, Any], log: TransformationLog) -> ChartSpec:
    """只改配色，不改任何数值。recolor 形如 {"colors": {"series_id": "#hex"}}。"""
    new_spec = copy.deepcopy(spec)
    for sid, color in recolor.get("colors", {}).items():
        for s in new_spec.series:
            if s.id == sid:
                s.color = color
                log.add("recolor", f"系列 {sid} 改色 → {color}", params={"series": sid, "color": color})
                break
        else:
            raise KeyError(f"recolor 指定的系列不存在: {sid}")
    return new_spec


def run_once(
    in_dir: str,
    out_dir: str,
    work_dir: str,
    spec: ChartSpec,
    table_path: str,
    case_id: str,
    contract: dict[str, Any],
    log: TransformationLog,
    stem: str = "chart",
) -> dict[str, Any]:
    os.makedirs(out_dir, exist_ok=True)
    os.makedirs(work_dir, exist_ok=True)

    problems = spec.validate()
    if problems:
        payload = build_result(
            case_id, contract,
            {"summary": "规格校验失败", "problems": problems},
            [], [],
            status="failed",
            uncertainty=["规格校验未通过，未出图"],
            changes=[], confirmations=[],
            spec=spec, errors=problems,
        )
        write_result_json(os.path.join(out_dir, "result.json"), payload)
        write_provenance(os.path.join(out_dir, "provenance.json"), log, [table_path])
        return payload

    table = read_table(table_path)
    if not table.columns or table.n_rows() == 0:
        payload = build_result(
            case_id, contract,
            {"summary": "表格为空或无法解析", "table": table_path, "columns": table.columns},
            [], [FileVersion(table_path).to_dict()],
            status="failed",
            uncertainty=["源表格无可用列或无数据行"],
            changes=[], confirmations=[],
            spec=spec, errors=["表格为空"],
        )
        write_result_json(os.path.join(out_dir, "result.json"), payload)
        write_provenance(os.path.join(out_dir, "provenance.json"), log, [table_path])
        return payload

    log.add("read-table", f"读取表格 {os.path.basename(table_path)}",
            inputs=[table_path], params={"columns": table.columns, "n_rows": table.n_rows(),
                                         "sha256": table.version.sha256})

    try:
        data = ChartData(table=table, spec=spec)
        log.add("build-mapping", "建立 源数据→图元 双向映射",
                params={"n_categories": len(data.categories), "categories": data.categories,
                        "n_series": len(data.series), "n_mappings": len(data.mappings),
                        "missing": data.missing})
        if not data.categories or not data.mappings:
            payload = build_result(
                case_id, contract,
                {"summary": "无可用类别或图元映射（列缺失/类别为空）", "columns": table.columns,
                 "category_col": spec.category_col},
                [], [FileVersion(table_path).to_dict()],
                status="failed",
                uncertainty=["类别列或值列无匹配数据，未出图"],
                changes=[], confirmations=[],
                spec=spec, errors=["no categories or mappings"],
            )
            write_result_json(os.path.join(out_dir, "result.json"), payload)
            write_provenance(os.path.join(out_dir, "provenance.json"), log, [table_path])
            return payload

        builder = SvgBuilder(spec, data)
        svg_text = builder.build()
        svg_path = os.path.join(out_dir, f"{stem}.svg")
        with open(svg_path, "w", encoding="utf-8") as fh:
            fh.write(svg_text)
        log.add("write-svg", "写出分层可编辑 SVG", outputs=[svg_path])

        # 反算校验（首版 + 每次改值/改色后都做）
        ver = verify_svg(svg_text, data)
        log.add("verify", "图元↔源值反算校验", params=ver.to_dict())

        # 导出 PNG / PDF
        exports = export_all(svg_text, out_dir, stem, dpi=spec.style.dpi, log=log)
    except Exception as exc:
        payload = build_result(
            case_id, contract,
            {"summary": f"执行失败: {exc}", "table": table_path},
            [], [FileVersion(table_path).to_dict()],
            status="failed",
            uncertainty=[f"构建映射或绘制时抛出异常: {type(exc).__name__}: {exc}"],
            changes=[], confirmations=[],
            spec=spec, errors=[f"{type(exc).__name__}: {exc}"],
        )
        write_result_json(os.path.join(out_dir, "result.json"), payload)
        write_provenance(os.path.join(out_dir, "provenance.json"), log, [table_path])
        return payload

    # 保存规格与映射，供他人重跑
    spec_path = os.path.join(out_dir, f"{stem}.spec.json")
    save_spec(spec, spec_path)
    mapping_path = os.path.join(out_dir, f"{stem}.mapping.json")
    series_for_json = []
    for s in data.series:
        s2 = dict(s)
        if isinstance(s2.get("error"), ErrorSpec):
            s2["error"] = s2["error"].to_dict()
        series_for_json.append(s2)
    with open(mapping_path, "w", encoding="utf-8") as fh:
        json.dump({"categories": data.categories, "series": series_for_json,
                   "mappings": [m.to_dict() for m in data.mappings], "missing": data.missing},
                  fh, ensure_ascii=False, indent=2)

    files = [
        file_entry(svg_path, "editable-source", "分层可编辑 SVG（含 data-* 源映射与 metadata）"),
        file_entry(exports["png"].path, "export", f"PNG 位图 {exports['png'].note}", exports["png"].checks),
        file_entry(exports["pdf"].path, "export", f"PDF {exports['pdf'].note}", exports["pdf"].checks),
        file_entry(spec_path, "spec", "图表规格（数据/样式分离，可重跑）"),
        file_entry(mapping_path, "mapping", "图元↔源数据双向映射清单"),
    ]
    sources = [FileVersion(table_path).to_dict()]
    summary = {
        "summary": "已生成图并完成反算校验与导出",
        "chart_type": spec.chart_type,
        "n_categories": len(data.categories),
        "n_series": len(data.series),
        "n_mappings": len(data.mappings),
        "n_missing": len(data.missing),
        "verify": ver.to_dict(),
        "exports": {k: v.to_dict() for k, v in exports.items()},
    }
    status = "ok" if ver.ok and exports["png"].ok and exports["pdf"].ok else "partial"
    uncertainty = []
    if not ver.ok:
        uncertainty.append("反算校验未完全通过，见 verify.issues")
    if data.missing:
        uncertainty.append(f"有 {len(data.missing)} 个缺失/非数值单元格被留空，见 mapping.missing")
    if spec.y.scale == "log10":
        uncertainty.append("log10 轴：非正值不可绘制，需人工确认处理")
    warnings = list(spec.warnings)
    payload = build_result(
        case_id, contract, summary, files, sources, status,
        uncertainty=uncertainty,
        changes=[],
        confirmations=["轴标签/单位/误差线含义均按 chart_spec 声明的材料信息写入，未代选统计检验"],
        spec=spec, errors=None, warnings=warnings,
    )
    write_result_json(os.path.join(out_dir, "result.json"), payload)
    write_provenance(os.path.join(out_dir, "provenance.json"), log, [table_path])
    return payload


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="source_value_chart 运行入口")
    ap.add_argument("--input", default=_dir_from_env("SVC_INPUT", "/input"))
    ap.add_argument("--output", default=_dir_from_env("SVC_OUTPUT", "/app/output"))
    ap.add_argument("--work", default=_dir_from_env("SVC_WORK", "/app/work"))
    ap.add_argument("--spec", default=None, help="chart_spec.json 路径（缺省自动在 input 目录发现）")
    ap.add_argument("--table", default=None, help="数据表路径（缺省自动发现）")
    ap.add_argument("--case-id", default=None)
    ap.add_argument("--recolor", default=None, help="recolor.json（只改配色并复核数值不变）")
    ap.add_argument("--edit-values", default=None, help="edits.json（改值后重绘并反算复核）")
    ap.add_argument("--stem", default="chart")
    args = ap.parse_args(argv)

    log = TransformationLog()
    files = discover_files(args.input)
    case_id, contract = read_case_meta(files["case"])
    if args.case_id:
        case_id = args.case_id

    spec_path = args.spec or files["spec"]
    if not spec_path:
        payload = build_result(
            case_id, contract, {"summary": "未发现 chart_spec.json；请先按 SKILL.md 从 task.md 与材料抽取图表规格"},
            [], [], status="blocked",
            uncertainty=["缺少图表规格，需人工/Agent 抽取后重跑"],
            changes=[], confirmations=[],
            errors=["no chart_spec.json found"],
        )
        os.makedirs(args.output, exist_ok=True)
        write_result_json(os.path.join(args.output, "result.json"), payload)
        write_provenance(os.path.join(args.output, "provenance.json"), log, [])
        print(json.dumps({"status": "blocked", "reason": "no chart_spec.json"}, ensure_ascii=False))
        return 2

    spec = load_spec(spec_path)
    spec.resolve_palette()
    set_style_fonts(spec.style)

    table_path = args.table
    if not table_path:
        candidates = files["tables"]
        if spec.table_ref and os.path.exists(spec.table_ref):
            table_path = spec.table_ref
        elif candidates:
            table_path = candidates[0]
        else:
            payload = build_result(
                case_id, contract, {"summary": "未发现数据表文件"},
                [], [], status="blocked",
                uncertainty=["缺少源数据表（csv/tsv/xlsx）"],
                changes=[], confirmations=[],
                errors=["no table file found"],
            )
            os.makedirs(args.output, exist_ok=True)
            write_result_json(os.path.join(args.output, "result.json"), payload)
            write_provenance(os.path.join(args.output, "provenance.json"), log, [])
            print(json.dumps({"status": "blocked", "reason": "no table file"}, ensure_ascii=False))
            return 2

    if args.recolor:
        recolor = load_edits(args.recolor)
        spec = normalize_series(spec)
        spec2 = apply_recolor(spec, recolor, log)
        # 复用同表，只改样式：分别构建改色前后 SVG 做“数值不变”校验
        table = read_table(table_path)
        data2 = ChartData(table=table, spec=spec2)
        b_orig = SvgBuilder(spec, ChartData(table=table, spec=spec))
        b_new = SvgBuilder(spec2, data2)
        svg_orig = b_orig.build()
        svg_new = b_new.build()
        os.makedirs(args.output, exist_ok=True)
        with open(os.path.join(args.output, f"{args.stem}.svg"), "w", encoding="utf-8") as fh:
            fh.write(svg_new)
        with open(os.path.join(args.output, f"{args.stem}_original.svg"), "w", encoding="utf-8") as fh:
            fh.write(svg_orig)
        ver = verify_style_only(svg_orig, svg_new, data2)
        exports = export_all(svg_new, args.output, args.stem, dpi=spec2.style.dpi, log=log)
        files_out = [file_entry(os.path.join(args.output, f"{args.stem}.svg"), "editable-source"),
                     file_entry(os.path.join(args.output, f"{args.stem}_original.svg"), "original"),
                     file_entry(exports["png"].path, "export"), file_entry(exports["pdf"].path, "export")]
        payload = build_result(
            case_id, contract,
            {"summary": "改配色并复核数值不变", "verify": ver.to_dict(), "exports": {k: v.to_dict() for k, v in exports.items()}},
            files_out, [FileVersion(table_path).to_dict()], "ok" if ver.ok else "partial",
            uncertainty=[], changes=[r.to_dict() for r in log.records if r.type == "recolor"],
            confirmations=["改配色未改变数值，已通过反算比对"], spec=spec2,
        )
        write_result_json(os.path.join(args.output, "result.json"), payload)
        write_provenance(os.path.join(args.output, "provenance.json"), log, [table_path])
        print(json.dumps({"status": "ok" if ver.ok else "partial", "recolored": True}, ensure_ascii=False))
        return 0 if ver.ok else 1

    if args.edit_values:
        edits = load_edits(args.edit_values)
        edited_table = apply_value_edits(spec, table_path, edits, args.work, log)
        payload = run_once(args.input, args.output, args.work, spec, edited_table, case_id, contract, log, args.stem)
        print(json.dumps({"status": payload["status"]}, ensure_ascii=False))
        return 0 if payload["status"] == "ok" else 1

    payload = run_once(args.input, args.output, args.work, spec, table_path, case_id, contract, log, args.stem)
    print(json.dumps({"status": payload["status"]}, ensure_ascii=False))
    return 0 if payload["status"] == "ok" else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
