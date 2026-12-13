"""表格读取与规整。

只表达材料中已给出的值：不做插补、不猜测统计量。缺失值保留为 None，
类别顺序保留原始出现顺序或由 chart spec 显式指定。读取编码优先 UTF-8，
失败时回退 UTF-8-SIG / GB18030 / Latin-1，保证中英文表格都能读入。
"""

from __future__ import annotations

import csv
import io
import os
from dataclasses import dataclass, field
from typing import Any, Optional

from .provenance import FileVersion


def _read_text(path: str) -> str:
    raw = open(path, "rb").read()
    for enc in ("utf-8-sig", "utf-8", "gb18030", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def _sniff_delimiter(text: str) -> str:
    first = text.splitlines()[0] if text.splitlines() else ""
    for d in ("\t", ",", ";", "|"):
        if d in first:
            return d
    return ","


def _coerce(value: str) -> Any:
    s = value.strip()
    if s == "":
        return None
    # 常见缺失标记按空值处理
    if s.lower() in {"na", "n/a", "nan", "null", "none", "-", "—", "缺失"}:
        return None
    # 括号表示负值（财务/科研表格常见写法），如实解析
    if s.startswith("(") and s.endswith(")"):
        s = "-" + s[1:-1]
    try:
        if "." in s or "e" in s.lower() or "E" in s:
            return float(s)
        return int(s)
    except ValueError:
        return value  # 保持字符串（类别、实体名等）


@dataclass
class Table:
    """带列名与来源的表格，保留版本指纹与行定位。

    列名去首尾空白；重复列名加序号后缀避免覆盖；每行携带源行号
    （从 1 开始，含表头）以便“图元 → 源数据行列”的双向追溯。
    """

    name: str
    path: str
    columns: list[str]
    rows: list[list[Any]]
    source_row_numbers: list[int]
    version: FileVersion
    delimiter: str = field(default=",")
    meta: dict[str, Any] = field(default_factory=dict)

    def n_rows(self) -> int:
        return len(self.rows)

    def column_index(self, name: str) -> int:
        return self.columns.index(name)

    def cell(self, row_idx: int, col: Any) -> Any:
        """按列名或列号取单元格；越界返回 None。"""
        if isinstance(col, str):
            if col not in self.columns:
                raise KeyError(f"列不存在: {col} (可用列: {self.columns})")
            col = self.columns.index(col)
        if 0 <= row_idx < len(self.rows) and 0 <= col < len(self.rows[row_idx]):
            return self.rows[row_idx][col]
        return None

    def value(self, row_idx: int, col: Any) -> float | None:
        """取数值，非数值或缺失返回 None（不代选统计量）。"""
        v = self.cell(row_idx, col)
        if isinstance(v, bool):
            return None
        if isinstance(v, (int, float)):
            return float(v)
        return None

    def to_records(self) -> list[dict[str, Any]]:
        out = []
        for i, row in enumerate(self.rows):
            rec = {"__row__": self.source_row_numbers[i]}
            for j, col in enumerate(self.columns):
                rec[col] = row[j] if j < len(row) else None
            out.append(rec)
        return out


def read_delimited(path: str, name: Optional[str] = None) -> Table:
    text = _read_text(path)
    delim = _sniff_delimiter(text)
    reader = csv.reader(io.StringIO(text), delimiter=delim)
    lines = [r for r in reader]
    if not lines:
        return Table(
            name=name or os.path.basename(path),
            path=path,
            columns=[],
            rows=[],
            source_row_numbers=[],
            version=FileVersion(path),
            delimiter=delim,
        )
    raw_header = [c.strip() for c in lines[0]]
    seen: dict[str, int] = {}
    columns: list[str] = []
    for c in raw_header:
        if c == "":
            c = f"col_{len(columns) + 1}"
        if c in seen:
            seen[c] += 1
            c = f"{c}_{seen[c]}"
        else:
            seen[c] = 0
        columns.append(c)
    rows: list[list[Any]] = []
    src_rows: list[int] = []
    for i, line in enumerate(lines[1:], start=2):
        # 全空行跳过（保留数据行号对应关系）
        if not any(c.strip() for c in line):
            continue
        vals = [_coerce(c) for c in line]
        rows.append(vals)
        src_rows.append(i)
    return Table(
        name=name or os.path.basename(path),
        path=path,
        columns=columns,
        rows=rows,
        source_row_numbers=src_rows,
        version=FileVersion(path),
        delimiter=delim,
    )


def read_table(path: str, name: Optional[str] = None) -> Table:
    """按扩展名读取表格；xlsx 走 pandas，其余按分隔文本处理。"""
    ext = os.path.splitext(path)[1].lower()
    if ext in (".xlsx", ".xls"):
        return _read_excel(path, name)
    if ext == ".pdf":
        return _read_pdf_table(path, name)
    return read_delimited(path, name)


def _read_excel(path: str, name: Optional[str] = None) -> Table:
    try:
        import pandas as pd  # type: ignore
    except ImportError as exc:  # pragma: no cover
        raise RuntimeError("读取 xlsx 需要 pandas，请安装 requirements.txt 中的依赖") from exc
    df = pd.read_excel(path)
    columns = [str(c) for c in df.columns]
    rows = df.values.tolist()
    return Table(
        name=name or os.path.basename(path),
        path=path,
        columns=columns,
        rows=rows,
        source_row_numbers=list(range(2, len(rows) + 2)),
        version=FileVersion(path),
        delimiter="",
        meta={"engine": "pandas.read_excel"},
    )


def _read_pdf_table(path: str, name: Optional[str] = None) -> Table:
    """从 PDF 抽取文本表格。仅用 pdftotext -layout 的文本行；真正的
    复杂版面由 Agent 按 SKILL.md 的判断流程处理，本函数是可用兜底。"""
    import subprocess

    out = subprocess.run(
        ["pdftotext", "-layout", path, "-"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    text = out.stdout
    lines = [ln.rstrip() for ln in text.splitlines() if ln.strip()]
    if not lines:
        return Table(
            name=name or os.path.basename(path),
            path=path,
            columns=[],
            rows=[],
            source_row_numbers=[],
            version=FileVersion(path),
            delimiter="",
            meta={"engine": "pdftotext", "note": "无文本行"},
        )
    # 用连续空白切分，把每个非空 token 当作单元格
    header = lines[0].split()
    columns = [c.strip() if c.strip() else f"col_{i + 1}" for i, c in enumerate(header)]
    rows: list[list[Any]] = []
    src_rows: list[int] = []
    for i, ln in enumerate(lines[1:], start=2):
        tokens = [_coerce(t) for t in ln.split()]
        if tokens:
            rows.append(tokens)
            src_rows.append(i)
    return Table(
        name=name or os.path.basename(path),
        path=path,
        columns=columns,
        rows=rows,
        source_row_numbers=src_rows,
        version=FileVersion(path),
        delimiter="",
        meta={"engine": "pdftotext", "note": "按空白分列，复杂表格需人工核对列对齐"},
    )
