# 05 · NL2SQL 只读沙箱设计

## 一、五个模块

| 模块 | 职责 |
|---|---|
| `schema_registry.py` | 10 张视图、列白名单、中文术语索引、SQL 关键字白名单 |
| `replica.py` | Frappe REST → SQLite 只读副本；`_sync_log` 逐表对账；`mode=ro` + `PRAGMA query_only` |
| `sql_guard.py` | 执行前最后一道服务端硬约束，返回 `GuardedSQL` |
| `nl2sql.py` | 26 条意图模板 → 参数化 SQL；`RuleCompiler` 默认，`LLMCompiler` 可插拔 |
| `query_engine.py` | compile → guard → 执行 → 结论/来源/依据等级/降级提示 |

## 二、sql_guard 校验顺序（任一不过即 `SqlGuardError`，带具体原因）

1. 空/超长（>4000）/分号多语句/注释（`--`、`/*`）；
2. 写关键字：INSERT/UPDATE/DELETE/DROP/ALTER/CREATE/REPLACE/TRUNCATE/ATTACH/PRAGMA/…；
3. 仅允许**单段 SELECT**：禁止 CTE/WITH、UNION/INTERSECT/EXCEPT、子查询、SELECT *；
4. 提取 `FROM|JOIN` 表名，必须在「角色范围 ∩ 已注册视图」内；
5. 逐 identifier 白名单：仅允许已注册列 / 视图名 / SQL 关键字 / `AS` 别名 / `:参数名`；
6. 强制 LIMIT：无则补 200，有则压到上限 500。

角色范围来自 `erp_ai.guard.scope_for(role)`（服务端），
视图映射用 `spec.doctype in scope`。**这一步曾出过真实缺陷**：
初版把 `BY_VIEW` 的 key 当成 DocType，导致 Manager 范围为空、8 条测试变红，修复后全绿。

## 三、意图模板

26 条 `Intent`（`sandbox/nl2sql.py`），按命中关键词长度加权打分，长词优先：
逾期订单 / 逾期金额 / 待交付 / 客户排行 / 最大订单 / 订单汇总 / 订单状态 /
客户订单 / 客户清单 / 工单状态 / 交期倒挂 / 未开工 / 工单关联 / 质检不良 /
缺陷代码 / 良率概览 / 质检抽样 / BOM / 含工序 BOM / 工序链 / 物料 / 价格 /
仓库 / 库存单据 等。

参数槽位：`:as_of`（基准日，默认 `ERP_AS_OF=2026-12-18`）、`:kw`（客户名模糊匹配）。
未命中任何意图 → `fallback`：按术语索引选相关表返回 20 行明细，
标 `degraded=True` + `degraded_reason` + `E3`，**降级提示可见**。

`QA_CASES` 26 条即验收用例，逐条断言意图命中（`test_sandbox.test_02`）。

## 四、依据等级与来源引用

| 等级 | 含义 | 典型 |
|---|---|---|
| E1 | 直接查数，明细可在 ERP 按单据号回查 | 逾期订单、交期倒挂、质检不良 |
| E2 | 聚合推断，口径以 SQL 为准 | 客户排行、订单总额、状态分布 |
| E3 | 经验规则 / 降级结果，未经独立验证 | fallback、4M1E 候选根因 |

每条 `Answer.sources` 含 `erp_doctype`（ERPNext/xxx + 副本视图）与 `sql`
（可执行 SQL + LIMIT + 同步时间）。`Answer.sql` 与 `Answer.params` 可直接复跑。

## 五、对账与可回查证据

- `scripts/sync_replica.py` 打印 10 张表的 ERP 计数 / 副本计数 / 一致标记，不一致退出码 2。
- `test_sandbox.test_04`：`客户销售额排行` 各客户 `order_cnt` 之和 == `get_count("Sales Order")`。
- `test_sandbox.test_03`：逾期订单返回的每个 `name` 都在 ERP `list_doctype` 结果里（正面证据）。
- `test_sandbox.test_06`：Sales 查 `work_order` 被拒，查 `sales_order` 成功（越权对照组）。
- `test_sandbox.test_05`：7 类危险 SQL 逐条被拒；`test_10` 强制 LIMIT。

## 六、LLM 编译器（已实装，可插拔）

`LLMCompiler` 已实装（`ERP_AI_LLM_COMPILER=llm` 启用，默认 `rule` 保持零额度依赖与可复现）。
客户端 `agent/llm_client.py` 走 OpenAI 兼容端点，模型 `qwen4-max`（DashScope
`compatible-mode/v1`）；凭据只在客户端内，提示词不含 role 与 ERP 凭据。

编译流程与边界：

1. **白名单 prompt**：把 `schema_registry.TABLES` 的视图与列喂给 LLM，附 7 条硬性规则
   （单段 SELECT / 显式列 / 禁别名与子查询 / 强制 LIMIT / 参数仅 `:as_of`、`:kw`）与合法示例，
   要求只输出 JSON `{sql, evidence_level, description}`。
2. **规范化**：`_normalize_sql` 削掉 LLM 常犯的自创表别名（如 `quality_inspection qi`）与
   `表名.列` 前缀——实测不处理会被逐 identifier 白名单判为「标识符不在白名单」。
3. **结构自检**：`validate_structure(sql)`（新增，从 `validate` 拆出）只查结构与白名单，
   **不含角色范围判定**；自检不过即降级，不把 403 抛给用户。
4. **服务端越权判定**：自检通过后仍回 `QueryEngine.ask` 走 `validate(sql, role)`。
   LLM 产物合法但越表时照常 403 `data_scope_denied`（越权判定只在服务端）。
5. **失败带真实原因降级**：`LLMError`（欠费 `Arrearage` / 网络 / 空内容）、
   JSON 解析失败、`SqlGuardError` 自检失败，统一降级到 `RuleCompiler`，
   置 `degraded=True` 且 `degraded_reason` 写明上游原因；`last_status` 留可观测记录。

叙述增强：`Orchestrator` 在工具成功且未降级时，用**已核验数据摘要**让 LLM 复述 2~3 句结论；
结果记在 `AgentReply.llm`（`narrated` / `model` / `elapsed_ms` / `error_type`），
**不改既有 2 步 trace 契约**；叙述失败只记 `llm.status=degraded`，保留规则结论、不假绿。

已知口径风险（如实记录）：LLM 会自行加过滤条件（如 `docstatus=1`）导致行数与规则模板不同，
属**口径漂移**而非安全问题，`description` 与 `narrative` 会如实说明；这也是保留
`RuleCompiler` 作降级/对照的价值。凭据欠费时 `/api/agent/llm/status` 会返回
`probe.error_type=Arrearage` 与上游原文，而非「服务不可用」。

验收：`scripts/verify_llm.py` 端到端取证；`tests/test_llm.py` 11 条 FakeLLM 契约测试
（合法产物、欠费降级、别名规范化、危险 SQL 降级、越权仍拦、叙述增强/降级、凭据不外泄）。
