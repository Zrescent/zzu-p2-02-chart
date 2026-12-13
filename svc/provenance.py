"""来源与版本记录。

所有关键操作（读表、行/列变换、映射建立、导出、校验）都追加到
TransformationLog，使 result.json 与 provenance.json 能回答：
某个图元的值来自哪个文件、哪个版本、哪一行/列，经过哪些变换。
"""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass, field, asdict
from typing import Any, Optional


def sha256_file(path: str, block: int = 1 << 20) -> str:
    """计算文件的 SHA-256，作为内容版本指纹（读不到的返回空字符串）。"""
    try:
        h = hashlib.sha256()
        with open(path, "rb") as fh:
            while True:
                chunk = fh.read(block)
                if not chunk:
                    break
                h.update(chunk)
        return h.hexdigest()
    except OSError:
        return ""


def utcnow_iso() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@dataclass
class TransformationRecord:
    id: str
    type: str
    description: str
    inputs: list[str] = field(default_factory=list)
    outputs: list[str] = field(default_factory=list)
    params: dict[str, Any] = field(default_factory=dict)
    before: Optional[dict[str, Any]] = None
    after: Optional[dict[str, Any]] = None
    timestamp: str = field(default_factory=utcnow_iso)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class TransformationLog:
    """追加式操作日志，顺序即执行顺序。"""

    def __init__(self) -> None:
        self.records: list[TransformationRecord] = []
        self._counter = 0

    def add(
        self,
        type_: str,
        description: str,
        inputs: Optional[list[str]] = None,
        outputs: Optional[list[str]] = None,
        params: Optional[dict[str, Any]] = None,
        before: Optional[dict[str, Any]] = None,
        after: Optional[dict[str, Any]] = None,
    ) -> TransformationRecord:
        self._counter += 1
        rec = TransformationRecord(
            id=f"op-{self._counter:04d}",
            type=type_,
            description=description,
            inputs=inputs or [],
            outputs=outputs or [],
            params=params or {},
            before=before,
            after=after,
        )
        self.records.append(rec)
        return rec

    def to_list(self) -> list[dict[str, Any]]:
        return [r.to_dict() for r in self.records]

    def to_json(self) -> str:
        return json.dumps(self.to_list(), ensure_ascii=False, indent=2)


class FileVersion:
    """把文件路径与其内容指纹绑定，作为“以真实表格为准”的版本证据。"""

    def __init__(self, path: str) -> None:
        self.path = os.path.abspath(path)
        self.sha256 = sha256_file(self.path)
        self.size = os.path.getsize(self.path) if os.path.exists(self.path) else 0
        self.mtime = (
            os.path.getmtime(self.path) if os.path.exists(self.path) else None
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "sha256": self.sha256,
            "size_bytes": self.size,
            "mtime": self.mtime,
        }
