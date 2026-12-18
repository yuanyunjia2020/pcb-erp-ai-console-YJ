"""M2 · NL2SQL 只读沙箱。

链路：ErpPort（Frappe REST）→ 本地 SQLite 只读副本 → sql_guard → query_engine。
设计理由：不改动 ERP 容器、不直连生产库；副本行数可与 Frappe get_count 对账；
真 SQL 可单测、可审计、可复现。
"""
