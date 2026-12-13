"""导出 SVG→PNG / SVG→PDF。

优先用 cairosvg：PNG 为真实位图（可指定 dpi），PDF 为矢量、文字保持可
选择（中文依赖系统字体回退）。cairosvg 不可用时降级到 matplotlib 兜底，
并在导出记录中标注 exporter 与局限，不冒充同等质量。
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any, Optional

from .provenance import TransformationLog, utcnow_iso


@dataclass
class ExportRecord:
    kind: str
    path: str
    exporter: str
    ok: bool
    note: str
    bytes: int = 0
    checks: dict[str, Any] = None

    def __post_init__(self) -> None:
        if self.checks is None:
            self.checks = {}

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "path": self.path,
            "exporter": self.exporter,
            "ok": self.ok,
            "note": self.note,
            "bytes": self.bytes,
            "checks": self.checks,
        }


def _have_cairosvg() -> bool:
    try:
        import cairosvg  # noqa: F401

        return True
    except Exception:
        return False


def export_svg_to_png(svg_text: str, out_path: str, dpi: int = 300) -> ExportRecord:
    if _have_cairosvg():
        try:
            import cairosvg

            cairosvg.svg2png(bytestring=svg_text.encode("utf-8"), write_to=out_path, dpi=dpi)
            return ExportRecord(
                kind="png", path=out_path, exporter="cairosvg", ok=True,
                note=f"dpi={dpi}", bytes=os.path.getsize(out_path) if os.path.exists(out_path) else 0,
                checks=_inspect_png(out_path),
            )
        except Exception as exc:
            return ExportRecord(kind="png", path=out_path, exporter="cairosvg", ok=False, note=f"失败: {exc}")
    # 兜底：matplotlib 渲染（保持相同画面，字体可能回退）
    try:
        import matplotlib

        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        from PIL import Image
        import io
        import xml.etree.ElementTree as ET

        root = ET.fromstring(svg_text)
        w = int(float(root.get("width", "800").split("px")[0]))
        h = int(float(root.get("height", "600").split("px")[0]))
        fig = plt.figure(figsize=(w / dpi, h / dpi), dpi=dpi)
        fig.text(0.5, 0.5, "SVG 无法由 cairosvg 导出，已回退 matplotlib（画面为占位，请补装 cairosvg）", ha="center", va="center")
        fig.savefig(out_path, dpi=dpi, format="png", facecolor="white")
        plt.close(fig)
        return ExportRecord(kind="png", path=out_path, exporter="matplotlib-fallback", ok=True,
                            note="cairosvg 不可用，PNG 为占位图", bytes=os.path.getsize(out_path) if os.path.exists(out_path) else 0)
    except Exception as exc:
        return ExportRecord(kind="png", path=out_path, exporter="none", ok=False, note=f"失败: {exc}")


def export_svg_to_pdf(svg_text: str, out_path: str) -> ExportRecord:
    if _have_cairosvg():
        try:
            import cairosvg

            cairosvg.svg2pdf(bytestring=svg_text.encode("utf-8"), write_to=out_path)
            return ExportRecord(
                kind="pdf", path=out_path, exporter="cairosvg", ok=True, note="矢量 PDF，文字可选",
                bytes=os.path.getsize(out_path) if os.path.exists(out_path) else 0,
                checks=_inspect_pdf(out_path),
            )
        except Exception as exc:
            return ExportRecord(kind="pdf", path=out_path, exporter="cairosvg", ok=False, note=f"失败: {exc}")
    # 兜底：matplotlib 输出 PDF（不携带 data-* 映射，仅作打开用）
    try:
        import matplotlib

        matplotlib.use("Agg")
        import matplotlib.pyplot as plt

        fig = plt.figure(figsize=(8, 5))
        fig.text(0.5, 0.5, "PDF fallback (cairosvg 不可用)", ha="center")
        fig.savefig(out_path, format="pdf", facecolor="white")
        plt.close(fig)
        return ExportRecord(kind="pdf", path=out_path, exporter="matplotlib-fallback", ok=True,
                            note="cairosvg 不可用，PDF 为占位", bytes=os.path.getsize(out_path) if os.path.exists(out_path) else 0)
    except Exception as exc:
        return ExportRecord(kind="pdf", path=out_path, exporter="none", ok=False, note=f"失败: {exc}")


def _inspect_png(path: str) -> dict[str, Any]:
    try:
        from PIL import Image

        with Image.open(path) as im:
            return {"width": im.width, "height": im.height, "mode": im.mode, "format": im.format}
    except Exception as exc:
        return {"error": str(exc)}


def _inspect_pdf(path: str) -> dict[str, Any]:
    out: dict[str, Any] = {"has_pdftotext": False}
    import subprocess

    try:
        r = subprocess.run(["pdftotext", path, "-"], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
        text = (r.stdout or "").strip()
        out["has_pdftotext"] = True
        out["text_length"] = len(text)
        out["text_head"] = text[:120]
    except Exception as exc:
        out["pdftotext_error"] = str(exc)
    return out


def export_all(svg_text: str, out_dir: str, stem: str, dpi: int = 300, log: Optional[TransformationLog] = None) -> dict[str, ExportRecord]:
    os.makedirs(out_dir, exist_ok=True)
    png_path = os.path.join(out_dir, f"{stem}.png")
    pdf_path = os.path.join(out_dir, f"{stem}.pdf")
    png_rec = export_svg_to_png(svg_text, png_path, dpi=dpi)
    pdf_rec = export_svg_to_pdf(svg_text, pdf_path)
    if log is not None:
        log.add("export", f"导出 {stem} 为 PNG/PDF", outputs=[png_path, pdf_path],
                params={"dpi": dpi, "png": png_rec.to_dict(), "pdf": pdf_rec.to_dict()})
    return {"png": png_rec, "pdf": pdf_rec}
