"""ERP 端口定义（六边形架构的 Port）。

设计理由：适配器是"可替换实现"，业务层只依赖此抽象。
阶段一至三的 Port **不暴露任何写方法** —— 只读不是约定，是接口层的硬约束。
阶段四引入受控写回时，另行定义 WritableErpPort，不污染只读路径。
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any


class ErpPort(ABC):
    @abstractmethod
    def ping(self) -> dict[str, Any]:
        """探活，返回 {"message": "pong"}。"""

    @abstractmethod
    def get_count(self, doctype: str) -> int:
        """返回指定 DocType 的记录数。"""

    @abstractmethod
    def list_doctype(
        self, doctype: str, fields: list[str], limit: int = 20
    ) -> list[dict[str, Any]]:
        """只读列举记录，fields 显式声明，禁止 SELECT *。"""
