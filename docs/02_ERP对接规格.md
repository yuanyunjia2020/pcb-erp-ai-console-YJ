# 02 · ERP 对接规格

## 一、靶子系统

| 项 | 值 |
|---|---|
| 产品 | ERPNext / Frappe v16.63.0 |
| 容器 | `erpnext-frontend-1`（nginx + gunicorn）、`erpnext-backend-1`、`erpnext-db-1`（mariadb:11.8） |
| 端口 | `0.0.0.0:8080 -> 8080` |
| 站点 | `frontend` |
| 已装 App | `frappe`、`erpnext` |
| 无认证访问 | `/api/resource/Item` → 403 PermissionError（权限拦截，非服务故障） |

## 二、接入端点（Frappe 标准 REST）

| 用途 | 方法 | 路径 |
|---|---|---|
| 探活 | GET | `/api/method/ping` → `{"message":"pong"}` |
| 登录（回退用） | POST | `/api/method/login` `{"usr","pwd"}` |
| 计数 | GET | `/api/method/frappe.client.get_count?doctype=X` |
| 列举 | GET | `/api/resource/{DocType}?fields=[...]&limit_page_length=N` |
| API Key 生成 | POST | `/api/method/frappe.core.doctype.user.user.generate_keys` `{"user":"Administrator"}` |
| 提交/取消（造数期验证） | POST | `/api/method/frappe.client.submit` / `.cancel` |

**B+ 凭据升级**：已生成 `Administrator` 的 API Key/Secret，适配器优先用
`Authorization: token <key>:<secret>`；未配置时才回退到账号密码 session 登录。
凭据只从环境变量读取（`.env.example`），不硬编码。

## 三、DocType 字典与字段映射

副本视图名与 DocType 解耦（防腐层），完整注册见 `sandbox/schema_registry.py`。

| DocType | 视图 | 条数 | 关键字段 |
|---|---|---|---|
| Sales Order | sales_order | 10 | name, customer, transaction_date, delivery_date, status, grand_total, total_qty |
| Work Order | work_order | 14 | name, production_item, qty, status, planned_start_date, expected_delivery_date, sales_order, bom_no |
| Quality Inspection | quality_inspection | 4 | name, item_code, status, report_date, sample_size, **remarks（缺陷代码）** |
| BOM | bom | 10 | name, item, quantity, is_active, is_default, with_operations |
| Item | item | 39 | name, item_name, item_group, stock_uom, description |
| Item Price | item_price | 20 | item_code, price_list_rate, currency |
| Customer | customer | 6 | name, customer_name, customer_group, territory |
| Operation | operation | 12 | name, description, workstation |
| Warehouse | warehouse | 8 | name, warehouse_name, is_group, parent_warehouse |
| Stock Entry | stock_entry | 2 | name, purpose, posting_date, docstatus |

## 四、适配器契约

`ErpPort`（只读，阶段一至三不暴露任何写方法）：
`ping()` / `get_count(doctype)` / `list_doctype(doctype, fields, limit)`。

`FrappeRestAdapter` 实现要点：
- 每次调用前 `assert_readonly(doctype)` 与 `assert_readonly_request(method, path)`；
- 非 2xx 抛 `ErpError(status, url, body)`，**携带响应体**，不用"服务暂时不可用"兜底；
- `fields` 显式声明，禁 `SELECT *`。

`WritableErpPort`（独立，M8）：只允许 `status` / `remarks` / `description`，
且必须 `ERP_AI_ALLOW_WRITEBACK=true` + 已审批草稿 + API Key 凭据。

## 五、实测坑（造数期）

1. 新建 BOM 是草稿（docstatus=0），工单引用会 417「BOM 未提交」→ 走 `frappe.client.submit`。
2. 质检引用已取消的 Stock Entry 会被拒 → 换已提交单据 `MAT-STE-2026-00002`。
3. 质检 `description` 被 Item 描述自动覆盖 → 缺陷代码改存 `remarks`。
4. 工单 submit 触发连锁校验（车间仓→目标仓→每个物料来源仓），M0 止损，
   未强凑 Cancelled 样本；异常归因改用真实可回查的交期倒挂。
