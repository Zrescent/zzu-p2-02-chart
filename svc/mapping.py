"""数据到图元的双向映射与坐标换算。

PlotContext 是唯一负责“数据值 ↔ 图面坐标”换算的位置：绘制与反算校验
共用同一实现，避免两套逻辑不一致导致“改值后图元对不上”。

ValueMapping 记录每个图元的源单元格、源值、显示值（含单位倍率）、
图面位置与所属系列/类别，写入 SVG 的 data-* 属性和 mapping.json，
支持图→数据与数据→图双向回溯。
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Optional

from .spec import ChartSpec, SeriesSpec
from .tableio import Table


@dataclass
class ValueMapping:
    element_id: str
    series_id: str
    category: str
    row: int                 # 数据行号（1 起）
    col: str                 # 源列名
    source_value: Any        # 源单元格原值（可含字符串/None）
    numeric_value: Optional[float]
    display_value: Optional[float]   # 数值 × 单位倍率
    x_px: Optional[float] = None
    y_px: Optional[float] = None
    kind: str = "value"      # value / error / significance / category
    extra: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "element_id": self.element_id,
            "series_id": self.series_id,
            "category": self.category,
            "row": self.row,
            "col": self.col,
            "source_value": self.source_value,
            "numeric_value": self.numeric_value,
            "display_value": self.display_value,
            "x_px": self.x_px,
            "y_px": self.y_px,
            "kind": self.kind,
            "extra": self.extra,
        }


class PlotContext:
    """画布布局 + 坐标轴换算。所有坐标单位为像素（SVG 视口坐标系，y 向下）。"""

    def __init__(self, spec: ChartSpec, n_categories: int) -> None:
        s = spec.style
        self.spec = spec
        self.n_categories = n_categories
        self.width = s.width_px
        self.height = s.height_px
        # 留白：左 96 右 24 上 48 下 72（为轴标签/图例留空间）
        self.margin = {"left": 96, "right": 24, "top": 48, "bottom": 72}
        self.plot_left = self.margin["left"]
        self.plot_right = self.width - self.margin["right"]
        self.plot_top = self.margin["top"]
        self.plot_bottom = self.height - self.margin["bottom"]
        self.plot_w = self.plot_right - self.plot_left
        self.plot_h = self.plot_bottom - self.plot_top
        # 数据范围：包含误差线，包含 0（柱状图需要），否则由数据决定
        self.y_min, self.y_max = self._compute_yrange(spec)
        self.x_min = -0.5
        self.x_max = n_categories - 0.5 if n_categories > 0 else 0.5

    # ---------- 轴范围 ----------
    def _compute_yrange(self, spec: ChartSpec) -> tuple[float, float]:
        vals: list[float] = []
        # 由上层把数据值填充到 _data_values 后计算；这里先接受显式轴设置
        if spec.y.min_ is not None and spec.y.max_ is not None:
            return float(spec.y.min_), float(spec.y.max_)
        return 0.0, 1.0

    def set_yrange_from_values(self, values: list[float], lo_err: list[float], hi_err: list[float]) -> None:
        if self.spec.y.min_ is not None and self.spec.y.max_ is not None:
            self.y_min = float(self.spec.y.min_)
            self.y_max = float(self.spec.y.max_)
            return
        combined = [v for v in values if v is not None]
        if lo_err:
            combined += [v - e for v, e in zip(values, lo_err) if v is not None and e is not None]
        if hi_err:
            combined += [v + e for v, e in zip(values, hi_err) if v is not None and e is not None]
        if self.spec.chart_type in {"bar", "bar_grouped"} or self.spec.y.include_zero:
            combined.append(0.0)
        if not combined:
            self.y_min, self.y_max = 0.0, 1.0
            return
        lo = min(combined)
        hi = max(combined)
        if lo == hi:
            lo -= 1.0
            hi += 1.0
        pad = (hi - lo) * 0.08
        self.y_min = lo - pad
        self.y_max = hi + pad

    # ---------- 坐标换算 ----------
    def x_to_px(self, x: float) -> float:
        frac = (x - self.x_min) / (self.x_max - self.x_min)
        return self.plot_left + frac * self.plot_w

    def y_to_px(self, y: float) -> float:
        """线性或 log10 轴；返回像素 y。反算用 px_to_y 保证可逆。"""
        if self.spec.y.scale == "log10":
            if y <= 0:
                return self.plot_bottom  # 非正值落在底边之外，校验时记录
            lo = math.log10(max(self.y_min, 1e-12))
            hi = math.log10(self.y_max)
            frac = (math.log10(y) - lo) / (hi - lo)
        else:
            frac = (y - self.y_min) / (self.y_max - self.y_min)
        return self.plot_top + (1.0 - frac) * self.plot_h

    def px_to_y(self, px: float) -> float:
        frac = 1.0 - (px - self.plot_top) / self.plot_h
        if self.spec.y.scale == "log10":
            lo = math.log10(max(self.y_min, 1e-12))
            hi = math.log10(self.y_max)
            return 10 ** (lo + frac * (hi - lo))
        return self.y_min + frac * (self.y_max - self.y_min)

    def px_to_x(self, px: float) -> float:
        frac = (px - self.plot_left) / self.plot_w
        return self.x_min + frac * (self.x_max - self.x_min)

    # ---------- 刻度 ----------
    def y_ticks(self, n: int = 6) -> list[float]:
        if self.spec.y.scale == "log10":
            lo = math.ceil(math.log10(max(self.y_min, 1e-12)))
            hi = math.floor(math.log10(self.y_max))
            ticks = [10 ** e for e in range(lo, hi + 1)]
            return [t for t in ticks if t > 0]
        import numpy as np  # 仅刻度计算用 numpy，可降级

        try:
            return [float(v) for v in np.linspace(self.y_min, self.y_max, n)]
        except Exception:
            step = (self.y_max - self.y_min) / (n - 1)
            return [self.y_min + i * step for i in range(n)]

    def x_ticks(self, categories: list[str]) -> list[tuple[float, str]]:
        return [(float(i), c) for i, c in enumerate(categories)]

    # ---------- 与表格的映射 ----------
    @staticmethod
    def cell_number(table: Table, row_idx: int, col: str) -> Optional[float]:
        return table.value(row_idx, col)


@dataclass
class ChartData:
    """从 Table + ChartSpec 组装系列、类别与逐点映射。"""

    table: Table
    spec: ChartSpec
    categories: list[str] = field(default_factory=list)
    series: list[dict[str, Any]] = field(default_factory=list)
    values_by_series: dict[str, list[Optional[float]]] = field(default_factory=dict)
    errors_by_series: dict[str, dict[str, list[Optional[float]]]] = field(default_factory=dict)
    mappings: list[ValueMapping] = field(default_factory=list)
    missing: list[dict[str, Any]] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.build()

    def build(self) -> None:
        spec = self.spec
        t = self.table
        self.categories = list(spec.category_order) if spec.category_order else self._categories_from_table()
        # 系列：单系列时由 value_col 生成；多系列由 series 列表生成
        if spec.series:
            sdefs = spec.series
        elif spec.value_col:
            sdefs = [SeriesSpec(id="s1", label=spec.value_col, value_col=spec.value_col)]
        else:
            sdefs = []
        self.series = [{"id": s.id, "label": s.label, "value_col": s.value_col,
                        "color": s.color, "marker": s.marker, "line_style": s.line_style,
                        "order": s.order, "error": s.error} for s in sdefs]
        self.series.sort(key=lambda s: s["order"])
        self.values_by_series = {}
        self.errors_by_series = {}
        self.mappings = []
        self.missing = []
        for s in self.series:
            vals: list[Optional[float]] = []
            err_lo: list[Optional[float]] = []
            err_hi: list[Optional[float]] = []
            err_note = ""
            if s["error"] is not None:
                err_note = s["error"].meaning
            for ci, cat in enumerate(self.categories):
                ri = self._row_for_category(cat)
                if ri is None:
                    vals.append(None)
                    err_lo.append(None)
                    err_hi.append(None)
                    self.missing.append({"series": s["id"], "category": cat, "reason": "类别在源表中未找到"})
                    continue
                num = t.value(ri, s["value_col"])
                vals.append(num)
                if num is None:
                    self.missing.append({"series": s["id"], "category": cat, "row": t.source_row_numbers[ri], "col": s["value_col"], "reason": "源值为空/非数值"})
                # 误差
                e_lo = e_hi = None
                if s["error"] is not None:
                    e = s["error"]
                    if e.column:
                        e_lo = e_hi = t.value(ri, e.column)
                    else:
                        if e.lower_col:
                            e_lo = t.value(ri, e.lower_col)
                        if e.upper_col:
                            e_hi = t.value(ri, e.upper_col)
                err_lo.append(e_lo)
                err_hi.append(e_hi)
                # 映射记录
                self.mappings.append(ValueMapping(
                    element_id="",  # 绘制阶段填充
                    series_id=s["id"],
                    category=cat,
                    row=t.source_row_numbers[ri],
                    col=s["value_col"],
                    source_value=t.cell(ri, s["value_col"]),
                    numeric_value=num,
                    display_value=num * self.spec.y.unit_multiplier if num is not None else None,
                    kind="value",
                    extra={"error_meaning": err_note, "error_lo": e_lo, "error_hi": e_hi,
                           "unit_multiplier": self.spec.y.unit_multiplier},
                ))
            self.values_by_series[s["id"]] = vals
            self.errors_by_series[s["id"]] = {"lo": err_lo, "hi": err_hi, "meaning": err_note}

    def _categories_from_table(self) -> list[str]:
        col = self.spec.category_col
        if not col:
            return []
        idx = self.table.columns.index(col) if col in self.table.columns else -1
        if idx < 0:
            return []
        seen: list[str] = []
        for row in self.table.rows:
            v = row[idx] if idx < len(row) else None
            if v is None:
                continue
            s = str(v)
            if s not in seen:
                seen.append(s)
        return seen

    def _row_for_category(self, cat: str) -> Optional[int]:
        col = self.spec.category_col
        idx = self.table.columns.index(col) if col in self.table.columns else -1
        if idx < 0:
            return None
        # 精确字符串匹配，允许数值类别与字符串类别互相比较
        for i, row in enumerate(self.table.rows):
            v = row[idx] if idx < len(row) else None
            if v is None:
                continue
            if str(v) == cat or (isinstance(v, (int, float)) and str(v) == cat):
                return i
        return None
