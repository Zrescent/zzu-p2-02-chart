"""分层可编辑 SVG 构建。

输出结构（层 id 稳定，便于在 Inkscape / Illustrator 中单独开关）：

- svc-metadata  规格、来源、版本、单位倍率
- svc-background
- svc-grid
- svc-axes      轴线、刻度、刻度标签、轴标题
- svc-series-*  每个系列一层（柱/点/线/箱）
- svc-errors    误差线
- svc-significance 显著性标记（只画材料给出的）
- svc-legend
- svc-annotations 标题与备注

每个数据图元带 data-source-row / data-source-col / data-source-value /
data-display-value / data-series / data-category 属性，供反算校验与人工复核。
"""

from __future__ import annotations

import html
import json
from typing import Any, Optional

from .mapping import ChartData, PlotContext, ValueMapping
from .spec import ChartSpec


def _esc(text: Any) -> str:
    return html.escape(str(text), quote=True)


def _num(v: Any) -> Optional[float]:
    return v if isinstance(v, (int, float)) else None


class SvgBuilder:
    def __init__(self, spec: ChartSpec, data: ChartData) -> None:
        self.spec = spec
        self.data = data
        self.ctx = self._build_context()
        self._assign_mapping_ids()

    def _build_context(self) -> PlotContext:
        ctx = PlotContext(self.spec, len(self.data.categories))
        # 收集数据值 + 误差上下界，确定 y 范围（非对称误差逐点取 v-lo / v+hi）
        vals: list[float] = []
        lower: list[float] = []
        upper: list[float] = []
        for sid, vs in self.data.values_by_series.items():
            err = self.data.errors_by_series[sid]
            for i, v in enumerate(vs):
                if v is None:
                    continue
                vals.append(v)
                lo = err["lo"][i]
                hi = err["hi"][i]
                if lo is not None:
                    lower.append(v - lo)
                if hi is not None:
                    upper.append(v + hi)
        ctx.set_yrange_from_values(vals, lower, upper)
        return ctx

    def _assign_mapping_ids(self) -> None:
        for i, m in enumerate(self.data.mappings):
            m.element_id = f"e-{m.series_id}-{i:03d}"

    # ---------- 图元绘制 ----------
    def _bars(self, parts: list[str]) -> None:
        ctx = self.ctx
        n_series = len(self.data.series)
        n_cat = len(self.data.categories)
        if n_cat == 0 or n_series == 0:
            return
        group_w = min(0.8 / n_series, 0.8)
        for si, s in enumerate(self.data.series):
            sid = s["id"]
            vals = self.data.values_by_series[sid]
            parts.append(f'<g id="svc-series-{_esc(sid)}" class="svc-series" data-series="{_esc(sid)}" data-label="{_esc(s["label"])}">')
            for ci, cat in enumerate(self.data.categories):
                v = vals[ci]
                if v is None:
                    continue  # 空值留空，映射记录在 missing 中
                x_center = ci
                offset = (si - (n_series - 1) / 2.0) * group_w if n_series > 1 else 0.0
                x_px = ctx.x_to_px(x_center + offset)
                y0 = ctx.y_to_px(0.0)
                y1 = ctx.y_to_px(v)
                top = min(y0, y1)
                h = abs(y0 - y1)
                bar_w = group_w * ctx.plot_w / max(n_cat, 1) * 0.9
                m = self._mapping_for(sid, ci)
                if m is not None:
                    m.kind = "bar"
                    m.x_px = x_px
                    m.y_px = y1
                    m.extra["zero_px"] = y0
                attrs = self._data_attrs(m)
                parts.append(
                    f'<rect id="{_esc(m.element_id)}" x="{x_px - bar_w / 2:.3f}" y="{top:.3f}" '
                    f'width="{bar_w:.3f}" height="{h:.3f}" fill="{_esc(s["color"])}" '
                    f'stroke="none" {attrs}/>'
                )
            parts.append("</g>")

    def _line_or_scatter(self, parts: list[str]) -> None:
        ctx = self.ctx
        for s in self.data.series:
            sid = s["id"]
            vals = self.data.values_by_series[sid]
            pts: list[tuple[float, float, int]] = []
            for ci, cat in enumerate(self.data.categories):
                v = vals[ci]
                if v is None:
                    continue
                x_px = ctx.x_to_px(float(ci))
                y_px = ctx.y_to_px(v)
                pts.append((x_px, y_px, ci))
            parts.append(f'<g id="svc-series-{_esc(sid)}" class="svc-series" data-series="{_esc(sid)}" data-label="{_esc(s["label"])}">')
            if self.spec.chart_type == "line" and pts:
                coords = " ".join(f"{x:.3f},{y:.3f}" for x, y, _ in pts)
                parts.append(
                    f'<polyline id="line-{_esc(sid)}" points="{coords}" fill="none" '
                    f'stroke="{_esc(s["color"])}" stroke-width="{self.spec.style.line_width}" '
                    f'data-series="{_esc(sid)}"/>'
                )
            for x_px, y_px, ci in pts:
                m = self._mapping_for(sid, ci)
                r = 4.0
                parts.append(
                    f'<circle id="{_esc(m.element_id)}" cx="{x_px:.3f}" cy="{y_px:.3f}" r="{r:.2f}" '
                    f'fill="{_esc(s["color"])}" stroke="#ffffff" stroke-width="0.8" {self._data_attrs(m)}/>'
                )
            parts.append("</g>")

    def _heatmap(self, parts: list[str]) -> None:
        # heatmap：series 为行，categories 为列，每单元格值来自 series.value_col
        ctx = self.ctx
        n_series = len(self.data.series)
        n_cat = len(self.data.categories)
        if n_series == 0 or n_cat == 0:
            return
        parts.append('<g id="svc-heatmap" class="svc-series">')
        cell_w = ctx.plot_w / n_cat
        cell_h = ctx.plot_h / n_series
        # 收集数值以确定色阶
        flat = [v for vs in self.data.values_by_series.values() for v in vs if v is not None]
        vmin, vmax = (min(flat), max(flat)) if flat else (0.0, 1.0)
        if vmin == vmax:
            vmax = vmin + 1.0
        for ri, s in enumerate(self.data.series):
            sid = s["id"]
            vals = self.data.values_by_series[sid]
            for ci, cat in enumerate(self.data.categories):
                v = vals[ci]
                x_px = ctx.plot_left + ci * cell_w
                y_px = ctx.plot_top + ri * cell_h
                color = "#eeeeee"
                if v is not None:
                    frac = (v - vmin) / (vmax - vmin)
                    color = self._heat_color(frac)
                m = self._mapping_for(sid, ci)
                if m is not None:
                    m.kind = "heatcell"
                    m.x_px = x_px + cell_w / 2
                    m.y_px = y_px + cell_h / 2
                    m.extra["fill"] = color
                parts.append(
                    f'<rect id="{_esc(m.element_id)}" x="{x_px:.3f}" y="{y_px:.3f}" '
                    f'width="{cell_w:.3f}" height="{cell_h:.3f}" fill="{color}" stroke="#ffffff" '
                    f'stroke-width="1" {self._data_attrs(m)}/>'
                )
                if v is not None:
                    tx = x_px + cell_w / 2
                    ty = y_px + cell_h / 2
                    parts.append(
                        f'<text x="{tx:.3f}" y="{ty:.3f}" text-anchor="middle" dominant-baseline="middle" '
                        f'font-family="{_esc(self.spec.style.font_family)}" font-size="10">{_esc(v)}</text>'
                    )
        parts.append("</g>")

    def _heat_color(self, frac: float) -> str:
        # 蓝→白→红发散色阶
        frac = max(0.0, min(1.0, frac))
        if frac < 0.5:
            t = frac / 0.5
            r = int(70 + (255 - 70) * t)
            g = int(120 + (255 - 120) * t)
            b = 220
        else:
            t = (frac - 0.5) / 0.5
            r = 255
            g = int(255 - (255 - 90) * t)
            b = int(220 - (220 - 90) * t)
        return f"#{r:02x}{g:02x}{b:02x}"

    def _boxplot(self, parts: list[str]) -> None:
        ctx = self.ctx
        n_series = len(self.data.series)
        group_w = min(0.8 / n_series, 0.8) if n_series else 0.6
        for si, s in enumerate(self.data.series):
            sid = s["id"]
            extra = s.get("extra", {})
            cols = extra or {"min": "min", "q1": "q1", "median": "median", "q3": "q3", "max": "max"}
            parts.append(f'<g id="svc-series-{_esc(sid)}" class="svc-series" data-series="{_esc(sid)}" data-label="{_esc(s["label"])}">')
            for ci, cat in enumerate(self.data.categories):
                ri = self.data._row_for_category(cat)
                if ri is None:
                    continue
                vals = {k: self.data.table.value(ri, v) for k, v in cols.items()}
                if any(v is None for v in vals.values()):
                    continue
                x_center = ci + (si - (n_series - 1) / 2.0) * group_w if n_series > 1 else ci
                x_px = ctx.x_to_px(x_center)
                half_w = group_w * ctx.plot_w / max(len(self.data.categories), 1) * 0.35
                y = {k: ctx.y_to_px(vals[k]) for k in vals}
                # 箱体
                m = ValueMapping(element_id=f"e-{sid}-{ci:03d}", series_id=sid, category=cat,
                                row=self.data.table.source_row_numbers[ri], col=str(cols.get("median")),
                                source_value=vals.get("median"), numeric_value=vals.get("median"),
                                display_value=vals.get("median"), x_px=x_px, y_px=y["median"], kind="box")
                m.extra.update({"q1": vals.get("q1"), "q3": vals.get("q3"),
                                "min": vals.get("min"), "max": vals.get("max"),
                                "median_px": y["median"]})
                parts.append(
                    f'<rect id="{_esc(m.element_id)}" x="{x_px - half_w:.3f}" y="{min(y["q1"], y["q3"]):.3f}" '
                    f'width="{half_w * 2:.3f}" height="{abs(y["q3"] - y["q1"]):.3f}" fill="{_esc(s["color"])}" '
                    f'fill-opacity="0.35" stroke="{_esc(s["color"])}" stroke-width="1.5" {self._data_attrs(m)}/>'
                )
                # 中位线
                parts.append(f'<line x1="{x_px - half_w:.3f}" y1="{y["median"]:.3f}" x2="{x_px + half_w:.3f}" y2="{y["median"]:.3f}" stroke="{_esc(s["color"])}" stroke-width="2"/>')
                # 须
                parts.append(f'<line x1="{x_px:.3f}" y1="{y["min"]:.3f}" x2="{x_px:.3f}" y2="{y["q1"]:.3f}" stroke="{_esc(s["color"])}" stroke-width="1.5"/>')
                parts.append(f'<line x1="{x_px:.3f}" y1="{y["q3"]:.3f}" x2="{x_px:.3f}" y2="{y["max"]:.3f}" stroke="{_esc(s["color"])}" stroke-width="1.5"/>')
            parts.append("</g>")

    def _mapping_for(self, sid: str, ci: int) -> Optional[ValueMapping]:
        for m in self.data.mappings:
            if m.series_id == sid and m.category == self.data.categories[ci]:
                return m
        return None

    def _data_attrs(self, m: Optional[ValueMapping]) -> str:
        if m is None:
            return ""
        extra = ""
        if m.kind == "bar" and "zero_px" in m.extra:
            extra = f' data-zero-px="{_esc(m.extra["zero_px"])}"'
        return (
            f'data-source-row="{_esc(m.row)}" data-source-col="{_esc(m.col)}" '
            f'data-source-value="{_esc(m.source_value)}" '
            f'data-display-value="{_esc("" if m.display_value is None else m.display_value)}" '
            f'data-series="{_esc(m.series_id)}" data-category="{_esc(m.category)}" '
            f'data-kind="{_esc(m.kind)}"{extra}'
        )

    # ---------- 轴、图例、显著性 ----------
    def _axes(self, parts: list[str]) -> None:
        ctx = self.ctx
        y = self.spec.y
        parts.append('<g id="svc-axes">')
        # 轴线
        parts.append(f'<line x1="{ctx.plot_left:.3f}" y1="{ctx.plot_bottom:.3f}" x2="{ctx.plot_right:.3f}" y2="{ctx.plot_bottom:.3f}" stroke="{_esc(self.spec.style.axis_color)}" stroke-width="1"/>')
        parts.append(f'<line x1="{ctx.plot_left:.3f}" y1="{ctx.plot_top:.3f}" x2="{ctx.plot_left:.3f}" y2="{ctx.plot_bottom:.3f}" stroke="{_esc(self.spec.style.axis_color)}" stroke-width="1"/>')
        # y 刻度
        for t in ctx.y_ticks(6):
            py = ctx.y_to_px(t)
            label = f"{t * y.unit_multiplier:g}"
            parts.append(f'<line x1="{ctx.plot_left:.3f}" y1="{py:.3f}" x2="{ctx.plot_left - 5:.3f}" y2="{py:.3f}" stroke="{_esc(self.spec.style.axis_color)}" stroke-width="1"/>')
            parts.append(f'<text x="{ctx.plot_left - 8:.3f}" y="{py:.3f}" text-anchor="end" dominant-baseline="middle" font-family="{_esc(self.spec.style.font_family)}" font-size="{self.spec.style.font_size}">{_esc(label)}</text>')
        # x 类别刻度
        for xi, cat in ctx.x_ticks(self.data.categories):
            px = ctx.x_to_px(xi)
            parts.append(f'<line x1="{px:.3f}" y1="{ctx.plot_bottom:.3f}" x2="{px:.3f}" y2="{ctx.plot_bottom + 5:.3f}" stroke="{_esc(self.spec.style.axis_color)}" stroke-width="1"/>')
            parts.append(f'<text x="{px:.3f}" y="{ctx.plot_bottom + 20:.3f}" text-anchor="middle" font-family="{_esc(self.spec.style.font_family)}" font-size="{self.spec.style.font_size}">{_esc(cat)}</text>')
        # 轴标题
        xlabel = self.spec.x.label or self.spec.category_col
        ylabel = (y.label or "value")
        if y.unit:
            ylabel += f" ({y.unit})"
        parts.append(f'<text x="{(ctx.plot_left + ctx.plot_right) / 2:.3f}" y="{ctx.height - 18:.3f}" text-anchor="middle" font-family="{_esc(self.spec.style.font_family)}" font-size="{self.spec.style.font_size + 1}">{_esc(xlabel)}</text>')
        parts.append(f'<text x="22" y="{(ctx.plot_top + ctx.plot_bottom) / 2:.3f}" text-anchor="middle" font-family="{_esc(self.spec.style.font_family)}" font-size="{self.spec.style.font_size + 1}" transform="rotate(-90 22 {(ctx.plot_top + ctx.plot_bottom) / 2:.3f})">{_esc(ylabel)}</text>')
        parts.append("</g>")

    def _grid(self, parts: list[str]) -> None:
        if not self.spec.style.show_grid:
            return
        ctx = self.ctx
        parts.append(f'<g id="svc-grid" stroke="{_esc(self.spec.style.grid_color)}" stroke-width="0.5">')
        for t in ctx.y_ticks(6):
            py = ctx.y_to_px(t)
            parts.append(f'<line x1="{ctx.plot_left:.3f}" y1="{py:.3f}" x2="{ctx.plot_right:.3f}" y2="{py:.3f}"/>')
        parts.append("</g>")

    def _errors(self, parts: list[str]) -> None:
        ctx = self.ctx
        parts.append('<g id="svc-errors">')
        for s in self.data.series:
            sid = s["id"]
            err = self.data.errors_by_series.get(sid)
            if not err:
                continue
            vals = self.data.values_by_series[sid]
            for ci, cat in enumerate(self.data.categories):
                v = vals[ci]
                if v is None:
                    continue
                lo = err["lo"][ci]
                hi = err["hi"][ci]
                x_px = ctx.x_to_px(float(ci))
                if lo is not None:
                    ylo = ctx.y_to_px(v - lo) if v is not None else ctx.y_to_px(lo)
                    yv = ctx.y_to_px(v) if v is not None else ctx.y_to_px(0.0)
                    parts.append(f'<line x1="{x_px:.3f}" y1="{ylo:.3f}" x2="{x_px:.3f}" y2="{yv:.3f}" stroke="{_esc(s["color"])}" stroke-width="1.2" data-error-meaning="{_esc(err["meaning"])}" data-series="{_esc(sid)}"/>')
                    parts.append(f'<line x1="{x_px - 4:.3f}" y1="{ylo:.3f}" x2="{x_px + 4:.3f}" y2="{ylo:.3f}" stroke="{_esc(s["color"])}" stroke-width="1.2"/>')
                if hi is not None:
                    yhi = ctx.y_to_px(v + hi) if v is not None else ctx.y_to_px(hi)
                    yv = ctx.y_to_px(v) if v is not None else ctx.y_to_px(0.0)
                    parts.append(f'<line x1="{x_px:.3f}" y1="{yv:.3f}" x2="{x_px:.3f}" y2="{yhi:.3f}" stroke="{_esc(s["color"])}" stroke-width="1.2" data-error-meaning="{_esc(err["meaning"])}" data-series="{_esc(sid)}"/>')
                    parts.append(f'<line x1="{x_px - 4:.3f}" y1="{yhi:.3f}" x2="{x_px + 4:.3f}" y2="{yhi:.3f}" stroke="{_esc(s["color"])}" stroke-width="1.2"/>')
        parts.append("</g>")

    def _significance(self, parts: list[str]) -> None:
        if not self.spec.significance:
            return
        ctx = self.ctx
        parts.append('<g id="svc-significance">')
        y_top = ctx.y_max
        for i, sig in enumerate(self.spec.significance):
            cats = [c for c in sig.between if c in self.data.categories]
            if len(cats) < 2:
                continue
            x0 = ctx.x_to_px(float(self.data.categories.index(cats[0])))
            x1 = ctx.x_to_px(float(self.data.categories.index(cats[-1])))
            yy = ctx.y_to_px(y_top) - 14 - i * 20
            parts.append(f'<line x1="{x0:.3f}" y1="{yy:.3f}" x2="{x1:.3f}" y2="{yy:.3f}" stroke="#333333" stroke-width="1"/>')
            parts.append(f'<line x1="{x0:.3f}" y1="{yy:.3f}" x2="{x0:.3f}" y2="{yy + 5:.3f}" stroke="#333333" stroke-width="1"/>')
            parts.append(f'<line x1="{x1:.3f}" y1="{yy:.3f}" x2="{x1:.3f}" y2="{yy + 5:.3f}" stroke="#333333" stroke-width="1"/>')
            parts.append(f'<text x="{(x0 + x1) / 2:.3f}" y="{yy - 4:.3f}" text-anchor="middle" font-family="{_esc(self.spec.style.font_family)}" font-size="{self.spec.style.font_size}">{_esc(sig.label)}</text>')
        parts.append("</g>")

    def _legend(self, parts: list[str]) -> None:
        if len(self.data.series) <= 1:
            return
        ctx = self.ctx
        x = ctx.plot_right - 140
        y = ctx.plot_top + 10
        parts.append(f'<g id="svc-legend" font-family="{_esc(self.spec.style.font_family)}" font-size="{self.spec.style.font_size}">')
        for s in self.data.series:
            parts.append(f'<rect x="{x:.3f}" y="{y:.3f}" width="14" height="14" fill="{_esc(s["color"])}"/>')
            parts.append(f'<text x="{x + 20:.3f}" y="{y + 11:.3f}" font-family="{_esc(self.spec.style.font_family)}" font-size="{self.spec.style.font_size}">{_esc(s["label"])}</text>')
            y += 20
        parts.append("</g>")

    def _annotations(self, parts: list[str]) -> None:
        ctx = self.ctx
        parts.append(f'<g id="svc-annotations">')
        if self.spec.title:
            parts.append(f'<text x="{self.ctx.width / 2:.3f}" y="24" text-anchor="middle" font-family="{_esc(self.spec.style.font_family)}" font-size="{self.spec.style.font_size + 3}" font-weight="bold">{_esc(self.spec.title)}</text>')
        parts.append("</g>")

    # ---------- 组装 ----------
    def build(self) -> str:
        parts: list[str] = []
        parts.append(self._metadata())
        parts.append(f'<g id="svc-background"><rect x="0" y="0" width="{self.ctx.width}" height="{self.ctx.height}" fill="{_esc(self.spec.style.background)}"/></g>')
        self._grid(parts)
        self._axes(parts)
        if self.spec.chart_type == "bar" or self.spec.chart_type == "bar_grouped":
            self._bars(parts)
        elif self.spec.chart_type in {"line", "scatter"}:
            self._line_or_scatter(parts)
        elif self.spec.chart_type == "box":
            self._boxplot(parts)
        elif self.spec.chart_type == "heatmap":
            self._heatmap(parts)
        self._errors(parts)
        self._significance(parts)
        self._legend(parts)
        self._annotations(parts)
        body = "\n".join(parts)
        return (
            f'<?xml version="1.0" encoding="UTF-8"?>\n'
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{self.ctx.width}" height="{self.ctx.height}" '
            f'viewBox="0 0 {self.ctx.width} {self.ctx.height}">\n'
            f"{body}\n</svg>\n"
        )

    def _metadata(self) -> str:
        md = {
            "skill": "source_value_chart",
            "spec": self.spec.to_dict(),
            "layout": {
                "margin": self.ctx.margin,
                "plot_left": self.ctx.plot_left,
                "plot_right": self.ctx.plot_right,
                "plot_top": self.ctx.plot_top,
                "plot_bottom": self.ctx.plot_bottom,
                "plot_w": self.ctx.plot_w,
                "plot_h": self.ctx.plot_h,
                "y_min": self.ctx.y_min,
                "y_max": self.ctx.y_max,
            },
            "source_file_version": self.data.table.version.to_dict(),
            "table_ref": self.spec.table_ref or self.data.table.path,
            "n_categories": len(self.data.categories),
            "categories": self.data.categories,
            "unit_multiplier": self.spec.y.unit_multiplier,
            "missing": self.data.missing,
        }
        return f'<g id="svc-metadata" style="display:none"><![CDATA[{json.dumps(md, ensure_ascii=False)}]]></g>'
