"""BM25 轻量检索器（标准库实现，零第三方依赖）。

设计理由：B+ 品级要能复现、能单测，不引向量库/嵌入模型；
中文用字符 bigram 词项，英文按词切分，返回带分数与依据等级的命中片段。
"""
from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass

from .corpus import Document


@dataclass(frozen=True)
class Hit:
    doc: Document
    score: float
    snippet: str

    def to_dict(self) -> dict[str, object]:
        return {
            **self.doc.to_dict(), "score": round(self.score, 4),
            "snippet": self.snippet,
        }


def tokenize(text: str) -> list[str]:
    """中文 bigram + 英文/数字词。"""
    s = text.lower()
    cn = re.findall(r"[\u4e00-\u9fff]+", s)
    en = re.findall(r"[a-z0-9_]+", s)
    out: list[str] = []
    for seg in cn:
        if len(seg) == 1:
            out.append(seg)
        else:
            out.extend(seg[i:i + 2] for i in range(len(seg) - 1))
    out.extend(t for t in en if len(t) > 1)
    return out


class Retriever:
    def __init__(self, docs: list[Document], k1: float = 1.5, b: float = 0.75):
        self.docs = docs
        self.k1, self.b = k1, b
        self.tfs = [Counter(tokenize(d.title + " " + d.content)) for d in docs]
        self.lengths = [sum(c.values()) for c in self.tfs]
        self.avgdl = (sum(self.lengths) / len(docs)) if docs else 1.0
        df: Counter[str] = Counter()
        for tf in self.tfs:
            df.update(tf.keys())
        self.idf = {
            t: math.log(1 + (len(docs) - n + 0.5) / (n + 0.5))
            for t, n in df.items()
        }

    def search(self, query: str, top_k: int = 3) -> list[Hit]:
        q = Counter(tokenize(query))
        scored: list[tuple[float, int]] = []
        for i, tf in enumerate(self.tfs):
            dl = self.lengths[i] or 1
            score = 0.0
            for t, qf in q.items():
                if t not in tf:
                    continue
                idf = self.idf.get(t, 0.0)
                denom = tf[t] + self.k1 * (1 - self.b + self.b * dl / self.avgdl)
                score += idf * (tf[t] * (self.k1 + 1)) / denom * min(qf, 3)
            if score > 0:
                scored.append((score, i))
        scored.sort(reverse=True)
        hits: list[Hit] = []
        for score, i in scored[:top_k]:
            d = self.docs[i]
            hits.append(Hit(d, score, d.content[:260]))
        return hits
