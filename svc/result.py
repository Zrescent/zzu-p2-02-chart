"""组装 result.json 与 provenance.json。

result.json 始终保留 case_id 与 output_contract 的全部原始字段，并新增
result、files、sources、status、uncertainty、version、changes、confirmations。
缺材料、无法判定、执行失败三类状态分开记录，部分完成时列出缺口。
"""

from __future__ import annotations

import json
import os
from typing import Any, Optional

from .provenance import TransformationLog, FileVersion, utcnow_iso
from .spec import ChartSpec


def build_result(
    case_id: str,
    output_contract: dict[str, Any],
    result_summary: dict[str, Any],
    files: list[dict[str, Any]],
    sources: list[dict[str, Any]],
    status: str,
    uncertainty: list[str],
    changes: list[dict[str, Any]],
    confirmations: list[str],
    spec: Optional[ChartSpec] = None,
    errors: Optional[list[str]] = None,
    warnings: Optional[list[str]] = None,
) -> dict[str, Any]:
    payload = {
        "case_id": case_id,
        "output_contract": output_contract,  # 原样保留全部字段
        "status": status,  # ok / partial / failed / blocked
        "result": result_summary,
        "files": files,
        "sources": sources,
        "uncertainty": uncertainty,
        "version": {
            "skill": "source_value_chart",
            "produced_at": utcnow_iso(),
        },
        "changes": changes,
        "confirmations": confirmations,
    }
    if errors is not None:
        payload["errors"] = errors
    if warnings is not None:
        payload["warnings"] = warnings
    if spec is not None:
        payload["chart_spec"] = spec.to_dict()
    return payload


def write_result_json(path: str, payload: dict[str, Any]) -> None:
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=2)


def write_provenance(path: str, log: TransformationLog, table_files: list[str]) -> None:
    doc = {
        "skill": "source_value_chart",
        "operations": log.to_list(),
        "source_file_versions": [FileVersion(f).to_dict() for f in table_files],
        "produced_at": utcnow_iso(),
    }
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(doc, fh, ensure_ascii=False, indent=2)


def file_entry(path: str, role: str, note: str = "", checks: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    entry: dict[str, Any] = {"path": path, "role": role, "note": note}
    if os.path.exists(path):
        entry["bytes"] = os.path.getsize(path)
    if checks:
        entry["checks"] = checks
    return entry
