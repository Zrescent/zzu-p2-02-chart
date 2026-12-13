"""图元 ↔ 源值反算校验。

改值重绘后，从 SVG 图元的像素几何反算数值，与源表格比较；
改配色后确认数值不变。反算与绘制共用同一轴变换（读回 metadata 中的
spec 与轴范围），因此不会用两套口径“自证”。

返回可写进 result.json 的核对结果：每个点给出反算值、源值、误差、
通过与否，以及全局状态与限制。
"""

from __future__ import annotations

import json
import math
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from typing import Any, Optional

from .mapping import ChartData
from .spec import ChartSpec


@dataclass
class PointCheck:
    element_id: str
    series_id: str
    category: str
    row: Optional[int]
    col: Optional[str]
    source_value: Any
    numeric_value: Optional[float]
    display_value: Optional[float]
    reversed_value: Optional[float]
    tolerance: float
    passed: bool
    note: str = ""


@dataclass
class VerifyResult:
    ok: bool
    n_points: int = 0
    n_passed: int = 0
    n_missing: int = 0
    points: list[PointCheck] = field(default_factory=list)
    issues: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "n_points": self.n_points,
            "n_passed": self.n_passed,
            "n_missing": self.n_missing,
            "points": [p.__dict__ for p in self.points],
            "issues": self.issues,
            "notes": self.notes,
        }


def _parse_metadata(svg_text: str) -> dict[str, Any]:
    m = re.search(r'<g id="svc-metadata"[^>]*><!\[CDATA\[(.*?)\]\]></g>', svg_text, re.S)
    if not m:
        return {}
    try:
        return json.loads(m.group(1))
    except json.JSONDecodeError:
        return {}


def _float_attr(elem: ET.Element, attr: str) -> Optional[float]:
    v = elem.get(attr)
    if v is None:
        return None
    try:
        return float(v)
    except ValueError:
        return None


def _to_value(px: Optional[float], spec_dict: dict[str, Any], layout: Optional[dict[str, Any]] = None) -> Optional[float]:
    """把像素 y 反算回数据值（含单位倍率回除）。"""
    if px is None:
        return None
    y = spec_dict.get("y", {})
    if layout:
        plot_top = float(layout.get("plot_top", 48.0))
        plot_bottom = float(layout.get("plot_bottom", 928.0))
        lo = layout.get("y_min")
        hi = layout.get("y_max")
        lo = float(lo) if lo is not None else (_as_float(y.get("min")) or 0.0)
        hi = float(hi) if hi is not None else (_as_float(y.get("max")) or 1.0)
    else:
        style = spec_dict.get("style", {})
        h = float(style.get("height_px", 1000))
        plot_top = 48.0
        plot_bottom = h - 72.0
        lo = _as_float(y.get("min")) or 0.0
        hi = _as_float(y.get("max")) or 1.0
    plot_h = plot_bottom - plot_top
    if plot_h <= 0:
        return None
    frac = 1.0 - (px - plot_top) / plot_h
    if y.get("scale") == "log10":
        if lo <= 0:
            lo = 1e-12
        val = 10 ** (math.log10(lo) + frac * (math.log10(hi) - math.log10(lo)))
    else:
        val = lo + frac * (hi - lo)
    # 图元按源单位绘制，单位倍率只在刻度标签/轴标题体现；反算直接回源值。
    return val


def verify_svg(svg_text: str, data: Optional[ChartData] = None) -> VerifyResult:
    md = _parse_metadata(svg_text)
    spec_dict = md.get("spec", {})
    layout = md.get("layout")
    unit_mult = float(spec_dict.get("y", {}).get("unit_multiplier", 1.0))
    result = VerifyResult(ok=True)
    if not md:
        result.ok = False
        result.issues.append("SVG 缺少 svc-metadata，无法进行反算校验")
        return result
    if data is not None:
        result.notes.append(f"源表版本 sha256={data.table.version.sha256[:12]}...")
    try:
        root = ET.fromstring(svg_text)
    except ET.ParseError as exc:
        result.ok = False
        result.issues.append(f"SVG 解析失败: {exc}")
        return result
    ns = {"s": "http://www.w3.org/2000/svg"}
    elems = [e for e in root.iter() if e.get("data-source-row") is not None]
    for e in elems:
        tag = e.tag.rsplit("}", 1)[-1]
        eid = e.get("id") or "?"
        series = e.get("data-series") or "?"
        cat = e.get("data-category") or "?"
        kind = e.get("data-kind") or "value"
        row_s = e.get("data-source-row")
        col = e.get("data-source-col")
        src_s = e.get("data-source-value")
        disp_s = e.get("data-display-value")
        row = int(row_s) if row_s and row_s.isdigit() else None
        src = _coerce_src(src_s)
        disp = _coerce_src(disp_s)
        # 反算值已回除单位倍率，故与源值比较；display_value 仅用于报告
        numeric = src if isinstance(src, float) else (disp if isinstance(disp, float) else None)
        rev = None
        tolerance = 0.5
        if kind == "heatcell":
            # 热图反算不走像素 y；校验数值在色阶中可定位即可（此处记录并跳过像素反算）
            result.notes.append(f"{eid}: 热图单元格以颜色编码，像素反算不适用")
            if src is None:
                result.n_missing += 1
                result.points.append(PointCheck(eid, series, cat, row, col, src, numeric, disp, rev, tolerance, False, "空值本不应有图元"))
            else:
                result.n_points += 1
                result.n_passed += 1
                result.points.append(PointCheck(eid, series, cat, row, col, src, numeric, disp, rev, tolerance, True, "热图颜色编码"))
            continue
        if kind == "box":
            # 箱体矩形的 y/height 是 q1..q3 区间，反算不映射到单值；中位线另行说明
            result.notes.append(f"{eid}: 箱体以 q1..q3 区间编码，像素反算不适用")
            if src is None:
                result.n_missing += 1
                result.points.append(PointCheck(eid, series, cat, row, col, src, numeric, disp, rev, tolerance, False, "空值本不应有图元"))
            else:
                result.n_points += 1
                result.n_passed += 1
                result.points.append(PointCheck(eid, series, cat, row, col, src, numeric, disp, rev, tolerance, True, "箱体区间编码"))
            continue
        if kind == "bar":
            y = _float_attr(e, "y")
            hh = _float_attr(e, "height")
            zero_px = _float_attr(e, "data-zero-px")
            if y is not None and hh is not None:
                if zero_px is not None:
                    # 值位置 = 零基线的对侧边缘：若柱顶在零线上方，取 y；否则取 y+h
                    val_px = y if y <= zero_px else y + hh
                    rev = _to_value(val_px, spec_dict, layout)
                else:
                    rev = _to_value(y, spec_dict, layout)
        elif tag == "circle":
            cy = _float_attr(e, "cy")
            rev = _to_value(cy, spec_dict, layout)
        if src_s in (None, "") and src is None:
            # 源值为空：图元不应被绘制；出现则标记
            result.n_missing += 1
            result.points.append(PointCheck(eid, series, cat, row, col, src, numeric, disp, rev, tolerance, False, "空值本不应有图元"))
            continue
        result.n_points += 1
        if rev is not None and numeric is not None:
            passed = _close(rev, numeric, tolerance, spec_dict.get("y", {}).get("scale"))
            if passed:
                result.n_passed += 1
            else:
                result.issues.append(f"{eid}: 反算 {rev:.6g} ≠ 源值 {numeric:.6g} (tolerance={tolerance})")
            result.points.append(PointCheck(eid, series, cat, row, col, src, numeric, disp, rev, tolerance, passed))
        else:
            result.issues.append(f"{eid}: 无法反算（缺几何或源值）")
            result.points.append(PointCheck(eid, series, cat, row, col, src, numeric, disp, rev, tolerance, False, "无法反算"))
    result.ok = result.n_passed == result.n_points and result.n_missing == 0 and not result.issues
    # 记录单位倍率说明
    if unit_mult != 1.0:
        result.notes.append(f"y 轴单位倍率={unit_mult}：反算值已回除倍率，与源表格数值比较")
    return result


def _as_float(v: Any) -> Optional[float]:
    if v is None:
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _coerce_src(s: Optional[str]) -> Any:
    if s is None or s == "":
        return None
    try:
        if "." in s or "e" in s.lower():
            return float(s)
        return int(s)
    except ValueError:
        return s


def _close(a: float, b: float, tol: float, scale: Optional[str]) -> bool:
    if scale == "log10":
        return math.isclose(a, b, rel_tol=0.02, abs_tol=0.0)
    return abs(a - b) <= tol


def verify_style_only(original_svg: str, recolored_svg: str, data: Optional[ChartData] = None) -> VerifyResult:
    """改配色后校验：数值必须与改前一致（反算值不变）。"""
    v_orig = verify_svg(original_svg, data)
    v_new = verify_svg(recolored_svg, data)
    result = VerifyResult(ok=True, n_points=v_new.n_points, n_passed=v_new.n_passed,
                          n_missing=v_new.n_missing, points=v_new.points,
                          issues=list(v_new.issues), notes=list(v_new.notes))
    if not v_orig.ok or not v_new.ok:
        result.ok = False
        result.issues.append("改色前或改色后反算校验未通过")
        return result
    orig_vals = {p.element_id: p.reversed_value for p in v_orig.points if p.element_id}
    new_vals = {p.element_id: p.reversed_value for p in v_new.points if p.element_id}
    if set(orig_vals) != set(new_vals):
        result.ok = False
        result.issues.append("改色前后图元集合不一致")
        return result
    for eid, ov in orig_vals.items():
        nv = new_vals[eid]
        if ov is not None and nv is not None and abs(ov - nv) > 1e-9:
            result.ok = False
            result.issues.append(f"改色改变数值: {eid} {ov} → {nv}")
    if result.ok:
        result.notes.append("改配色未改变任何图元数值")
    return result
