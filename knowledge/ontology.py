"""PCB 工艺轻量本体：工序链、层叠结构、缺陷代码 → 4M1E 归因映射。

依据等级说明：本文件是「工程经验规则」，标记 E3（未经独立验证），
与从 ERP 实测数据得出的 E1/E2 结论严格区分，避免把经验当事实。
"""
from __future__ import annotations

from dataclasses import dataclass

# PCB 主流工序链（开料 → ... → FQC）
PROCESS_CHAIN: tuple[str, ...] = (
    "开料", "钻孔", "沉铜", "电镀", "图形转移", "蚀刻",
    "阻焊", "表面处理", "成型", "电测", "FQC",
)

# 层叠结构 → 典型物料
STACKUPS: dict[str, tuple[str, ...]] = {
    "4层 FR-4": ("CCL-FR4-1.6", "半固化片 PP", "铜箔", "干膜", "阻焊油墨"),
    "6层 HDI": ("CCL-FR4-1.0", "半固化片 PP", "铜箔", "干膜", "阻焊油墨", "钻针"),
    "2层 FPC": ("覆盖膜 CVL", "铜箔", "干膜", "阻焊油墨"),
}

# 缺陷代码 → (典型工序, 4M1E 主因维度, 常见原因)
DEFECT_4M1E: dict[str, tuple[str, str, str]] = {
    "开路/短路": ("电测", "Method/材料", "蚀刻不净或干膜显影不良导致线路残铜/断线"),
    "孔偏": ("钻孔", "Machine/设备", "钻针磨损、定位 PIN 偏移或叠板对位偏差"),
    "蚀刻不净": ("蚀刻", "Material/参数", "蚀刻液浓度/温度不足或线速过快"),
    "阻焊偏移": ("阻焊", "Man/作业", "对位曝光偏移、丝印网版定位偏差"),
    "阻抗超差": ("电测", "Method/设计", "层叠介质厚度与线宽/铜厚匹配偏差"),
    "板翘": ("成型", "Material/环境", "层压应力不均或板材吸湿"),
}


@dataclass(frozen=True)
class Edge:
    subject: str
    relation: str
    obj: str
    evidence: str = "E3"


def build_edges() -> list[Edge]:
    edges: list[Edge] = []
    for a, b in zip(PROCESS_CHAIN, PROCESS_CHAIN[1:]):
        edges.append(Edge(a, "next_process", b))
    for stack, materials in STACKUPS.items():
        for m in materials:
            edges.append(Edge(stack, "uses_material", m))
    for defect, (proc, dim, reason) in DEFECT_4M1E.items():
        edges.append(Edge(defect, "occurs_at", proc))
        edges.append(Edge(defect, "attributed_to", dim))
        edges.append(Edge(defect, "likely_cause", reason))
    return edges


class Ontology:
    def __init__(self):
        self.edges = build_edges()

    def neighbors(self, subject: str) -> list[Edge]:
        return [e for e in self.edges if e.subject == subject]

    def reverse(self, obj: str) -> list[Edge]:
        return [e for e in self.edges if e.obj == obj]

    def attribution(self, defect: str) -> dict[str, object] | None:
        """返回某缺陷的 4M1E 归因骨架，明确标注 E3 经验规则。"""
        if defect not in DEFECT_4M1E:
            return None
        proc, dim, reason = DEFECT_4M1E[defect]
        return {
            "defect": defect, "process": proc, "dimension": dim,
            "likely_cause": reason, "evidence_level": "E3",
            "note": "工程经验规则，须结合现场 4M1E 实测数据与 8D/FMEA 复核，不作为定论",
            "methodology": "8D / FMEA / SPC",
        }

    def size(self) -> int:
        return len(self.edges)
