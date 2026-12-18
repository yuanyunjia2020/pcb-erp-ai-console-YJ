"""M4 · 自研轻量 Agent 编排层（可单测、可控、可观测）。

边界：编排层只调用服务端受控工具，不持有 ERP 凭据、不直连 8080、
不参与身份与数据范围判定（由 application/auth.py 与 erp_ai/guard.py 执行）。
"""
