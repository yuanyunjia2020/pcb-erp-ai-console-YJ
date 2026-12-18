"""语料构建：ERP 实测数据（E1）+ PCB 工艺经验知识（E3）统一成可检索文档。

设计理由：RAG 的价值在「来源可追溯、等级可区分」。所有文档都带
source_type / source_ref / evidence_level，检索结果直接可 cites，
不把经验规则伪装成实测事实。
"""
from __future__ import annotations

from dataclasses import dataclass

from sandbox.replica import Replica

from .ontology import DEFECT_4M1E, PROCESS_CHAIN, STACKUPS, Ontology


@dataclass(frozen=True)
class Document:
    id: str
    title: str
    content: str
    source_type: str      # erp_data | engineering_rule | methodology
    source_ref: str
    evidence_level: str   # E1 | E3

    def to_dict(self) -> dict[str, str]:
        return {
            "id": self.id, "title": self.title, "source_type": self.source_type,
            "source_ref": self.source_ref, "evidence_level": self.evidence_level,
        }


def _rows_to_text(rows: list[dict], keys: list[str] | None = None) -> str:
    if not rows:
        return "（无记录）"
    keys = keys or list(rows[0].keys())
    return "\n".join(
        " | ".join(f"{k}={r.get(k, '')}" for k in keys) for r in rows
    )


def build_corpus(replica: Replica, ontology: Ontology | None = None) -> list[Document]:
    onto = ontology or Ontology()
    docs: list[Document] = []

    # ---- E1：ERP 实测数据 ----
    plans = [
        ("d_quality", "质检记录与缺陷代码", "quality_inspection",
         "SELECT name, item_code, status, report_date, remarks FROM quality_inspection LIMIT 100",
         "ERPNext/Quality Inspection"),
        ("d_operation", "工序主数据", "operation",
         "SELECT name, description, workstation FROM operation LIMIT 100",
         "ERPNext/Operation"),
        ("d_bom", "BOM 与层叠", "bom",
         "SELECT name, item, quantity, is_active, with_operations FROM bom LIMIT 100",
         "ERPNext/BOM"),
        ("d_item", "物料主数据", "item",
         "SELECT name, item_name, item_group, stock_uom FROM item LIMIT 100",
         "ERPNext/Item"),
        ("d_wo", "工单状态", "work_order",
         "SELECT name, production_item, status, planned_start_date, expected_delivery_date "
         "FROM work_order LIMIT 100",
         "ERPNext/Work Order"),
        ("d_so", "销售订单与交期", "sales_order",
         "SELECT name, customer, delivery_date, grand_total, status FROM sales_order LIMIT 100",
         "ERPNext/Sales Order"),
    ]
    for did, title, view, sql, ref in plans:
        try:
            rows = replica.query(sql)
        except Exception as exc:  # 副本缺表时如实降级为空语料，不伪造
            rows = []
            ref = f"{ref}（读取失败：{exc}）"
        docs.append(Document(
            did, title, _rows_to_text(rows), "erp_data", ref, "E1",
        ))

    # ---- E3：工艺经验规则 ----
    docs.append(Document(
        "k_process", "PCB 工序链",
        "典型工序顺序：" + " → ".join(PROCESS_CHAIN) +
        "。工序前后关系用于缺陷定位时的上游追溯。",
        "engineering_rule", "ontology/PROCESS_CHAIN", "E3",
    ))
    for stack, mats in STACKUPS.items():
        docs.append(Document(
            f"k_stack_{stack}", f"层叠结构 {stack}",
            f"{stack} 典型用料：" + "、".join(mats),
            "engineering_rule", "ontology/STACKUPS", "E3",
        ))
    for defect, (proc, dim, reason) in DEFECT_4M1E.items():
        docs.append(Document(
            f"k_defect_{defect}", f"缺陷 {defect} 的 4M1E 归因",
            f"缺陷「{defect}」常发生在「{proc}」工序，主因维度 {dim}；"
            f"常见原因：{reason}。此为工程经验规则，须结合现场 4M1E 实测数据与 8D/FMEA 复核。",
            "engineering_rule", "ontology/DEFECT_4M1E", "E3",
        ))
    docs.append(Document(
        "k_method", "归因方法论",
        "品质根因归因遵循 8D（D0~D8 围堵/根因/永久对策）、FMEA（严重度×发生度×探测度 RPN）、"
        "SPC（控制图判异）三套方法论；4M1E 维度为 Man/Machine/Material/Method/Environment。"
        "AI 输出为候选原因，不替代现场验证。",
        "methodology", "engineering_handbook/8D-FMEA-SPC", "E3",
    ))
    return docs
