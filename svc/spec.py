"""图表规格（chart spec）与校验。

规格把“材料里已给出的统计量”显式声明，把数据与样式分开：

- 数据侧：series、value_col、error 列、类别顺序、单位倍率、轴映射。
- 样式侧：colors、字体、线宽、面板尺寸、图例位置等，独立于数值。
- 显著性：只引用材料给出的标记与来源，不代选检验。
"""

from __future__ import annotations

import copy
import json
from dataclasses import dataclass, field
from typing import Any, Optional


def _num(v: Any) -> float | None:
    if v is None:
        return None
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    try:
        return float(str(v))
    except (TypeError, ValueError):
        return None


@dataclass
class ErrorSpec:
    """误差线定义。含义（sd/sem/ci/range/IQR）必须由材料给出，缺省标 unknown。"""

    column: Optional[str] = None          # 数值误差列（对称 ±）
    lower_col: Optional[str] = None       # 非对称下界
    upper_col: Optional[str] = None       # 非对称上界
    meaning: str = "unknown"              # sd / sem / ci / range / IQR / unknown
    note: str = ""                        # 材料原文说明或“未给出”

    def to_dict(self) -> dict[str, Any]:
        return {
            "column": self.column,
            "lower_col": self.lower_col,
            "upper_col": self.upper_col,
            "meaning": self.meaning,
            "note": self.note,
        }


@dataclass
class SeriesSpec:
    id: str
    label: str
    value_col: str
    error: Optional[ErrorSpec] = None
    color: str = "#000000"
    marker: str = "o"
    line_style: str = "-"
    order: int = 0
    extra: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        d = {
            "id": self.id,
            "label": self.label,
            "value_col": self.value_col,
            "color": self.color,
            "marker": self.marker,
            "line_style": self.line_style,
            "order": self.order,
        }
        if self.error is not None:
            d["error"] = self.error.to_dict()
        d.update(self.extra)
        return d


@dataclass
class SignificanceMark:
    """显著性标记：只引用材料给出的符号/水平与来源定位。"""

    label: str              # 如 "*", "**", "ns", "P<0.05"
    between: list[str]      # 涉及的类别/系列，如 ["Ctrl", "Drug"]
    source: str             # 来源定位，如 "正文第x段: P=0.032, t检验"
    y: Optional[float] = None  # 绘图 y 位置（可自动放置）
    extra: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "label": self.label,
            "between": self.between,
            "source": self.source,
            "y": self.y,
            **self.extra,
        }


@dataclass
class AxisSpec:
    label: str = ""
    unit: str = ""
    unit_multiplier: float = 1.0     # 显示值 = 数据值 × 该倍率；用于 mg→µg 等
    scale: str = "linear"            # linear / log10
    min_: Optional[float] = None     # None=自动
    max_: Optional[float] = None
    n_ticks: Optional[int] = None
    include_zero: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "label": self.label,
            "unit": self.unit,
            "unit_multiplier": self.unit_multiplier,
            "scale": self.scale,
            "min": self.min_,
            "max": self.max_,
            "n_ticks": self.n_ticks,
            "include_zero": self.include_zero,
        }


@dataclass
class StyleSpec:
    width_px: int = 1600
    height_px: int = 1000
    background: str = "#ffffff"
    font_family: str = "Arial, Microsoft YaHei, sans-serif"
    font_size: float = 12.0
    axis_color: str = "#333333"
    grid_color: str = "#dddddd"
    line_width: float = 1.5
    palette: list[str] = field(
        default_factory=lambda: [
            "#1f77b4", "#d62728", "#2ca02c", "#ff7f0e",
            "#9467bd", "#8c564b", "#e377c2", "#17becf",
        ]
    )
    show_grid: bool = True
    legend_position: str = "upper right"
    dpi: int = 300

    def to_dict(self) -> dict[str, Any]:
        return {
            "width_px": self.width_px,
            "height_px": self.height_px,
            "background": self.background,
            "font_family": self.font_family,
            "font_size": self.font_size,
            "axis_color": self.axis_color,
            "grid_color": self.grid_color,
            "line_width": self.line_width,
            "palette": self.palette,
            "show_grid": self.show_grid,
            "legend_position": self.legend_position,
            "dpi": self.dpi,
        }


@dataclass
class ChartSpec:
    chart_type: str                       # bar / bar_grouped / line / scatter / box / heatmap
    title: str = ""
    category_col: str = ""                # x 分类列（柱/折线/散点/箱线图的分类）
    category_order: list[str] = field(default_factory=list)
    value_col: str = ""                   # 单一系列时的值列
    series: list[SeriesSpec] = field(default_factory=list)
    x: AxisSpec = field(default_factory=AxisSpec)
    y: AxisSpec = field(default_factory=AxisSpec)
    significance: list[SignificanceMark] = field(default_factory=list)
    style: StyleSpec = field(default_factory=StyleSpec)
    table_ref: str = ""                   # 来源表名/路径
    source_note: str = ""                 # 数据来源与版本说明
    transformations: list[dict[str, Any]] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)   # 校验发现的问题（阻断性）
    warnings: list[str] = field(default_factory=list)  # 非阻断提示

    def to_dict(self) -> dict[str, Any]:
        return {
            "chart_type": self.chart_type,
            "title": self.title,
            "category_col": self.category_col,
            "category_order": self.category_order,
            "value_col": self.value_col,
            "series": [s.to_dict() for s in self.series],
            "x": self.x.to_dict(),
            "y": self.y.to_dict(),
            "significance": [s.to_dict() for s in self.significance],
            "style": self.style.to_dict(),
            "table_ref": self.table_ref,
            "source_note": self.source_note,
            "transformations": self.transformations,
            "errors": self.errors,
            "warnings": self.warnings,
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "ChartSpec":
        d = copy.deepcopy(d)
        style = StyleSpec(**d.pop("style", {}))
        x = AxisSpec(**d.pop("x", {}))
        y = AxisSpec(**d.pop("y", {}))
        series = [SeriesSpec(**{k: v for k, v in s.items() if k != "error"}, error=ErrorSpec(**s["error"]) if s.get("error") else None) for s in d.pop("series", [])]
        sig = [SignificanceMark(**s) for s in d.pop("significance", [])]
        return cls(style=style, x=x, y=y, series=series, significance=sig, **d)

    def resolve_palette(self) -> None:
        """把未显式指定颜色的系列按声明顺序套用调色板。"""
        for i, s in enumerate(self.series):
            if not s.color or s.color == "#000000":
                s.color = self.style.palette[i % len(self.style.palette)]

    def validate(self) -> list[str]:
        """阻断性校验：缺列/缺数据/图型不支持。非阻断问题进 warnings。"""
        problems: list[str] = []
        if self.chart_type not in {"bar", "bar_grouped", "line", "scatter", "box", "heatmap"}:
            problems.append(f"不支持的图型: {self.chart_type}")
        if self.category_col == "" and self.chart_type != "heatmap":
            problems.append("未指定 category_col")
        if not self.series and self.value_col == "" and self.chart_type != "heatmap":
            problems.append("既未指定 series 也未指定 value_col")
        if self.chart_type in {"box", "bar_grouped"} and not self.series:
            problems.append(f"{self.chart_type} 需要 series 列表")
        if self.y.scale not in {"linear", "log10"}:
            problems.append(f"不支持的 y 轴比例: {self.y.scale}")
        if self.y.unit_multiplier == 0:
            problems.append("y.unit_multiplier 不能为 0")
        return problems


def load_spec(path: str) -> ChartSpec:
    with open(path, "r", encoding="utf-8") as fh:
        d = json.load(fh)
    return ChartSpec.from_dict(d)


def save_spec(spec: ChartSpec, path: str) -> None:
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(spec.to_dict(), fh, ensure_ascii=False, indent=2)
