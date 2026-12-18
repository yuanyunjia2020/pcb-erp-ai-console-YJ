# 03 · PCB 数据改造规格（M0）

> 用户 2026-12-18 明确：业务数据后续统一改造为 PCB 内容。
> 当前库内 `FG-TWS-S1` / `PCBA-TWS` 为消费电子 PCBA 组装样本，仅用于验证链路。

## 一、目标与边界

把 ERPNext 的业务数据换成 PCB 制造业口径，**只换数据，不改表结构**，
使后续 NL2SQL 用例、5 类报告、知识库语料都落在真实 PCB 数据上。

**边界澄清（重要）**：`scripts/seed_pcb_data.py` 是**开发期运维/造数工具**，
直连 ERP REST 写接口，不经 `erp_ai/` 的只读适配器，也不受
`whitelist.assert_readonly_request` 约束——那条约束限制的是**AI 中台运行时与 Agent 的写回**，
不是环境准备。阶段四「受控写回（草稿→审批→审计）」不因本脚本而放松。

## 二、ERPNext 元数据实测（2026-12-18）

| 项 | 值 |
|---|---|
| Company | 源丰电子 |
| 币种 | 销售订单 HKD（conversion_rate 0.85888）；BOM CNY（1.0） |
| 价目表 | Standard Selling |
| 命名序列 | `SAL-ORD-.YYYY.-` / `MFG-WO-.YYYY.-` |
| item_group / stock_uom | Products / Nos（沿用现有主数据，避免新建 UOM） |

必填字段实测：

| DocType | 必填 |
|---|---|
| Item | item_code, item_group, stock_uom |
| Customer | customer_name, customer_type |
| Sales Order | company, naming_series, customer, order_type, transaction_date, currency, conversion_rate, selling_price_list, price_list_currency, plc_conversion_rate, items(子表), status |
| BOM | company, item, quantity, items(子表), currency, conversion_rate |
| Work Order | company, naming_series, production_item, bom_no, qty, planned_start_date, status |
| Quality Inspection | naming_series, report_date, status, inspection_type, reference_type, reference_name, item_code, sample_size, inspected_by（readings 子表实测非必填，缺陷代码写入 description） |
| Warehouse | warehouse_name, company |

## 三、PCB 数据模型

### 3.1 物料 Item（16 项）

| 编码 | 名称 | 类别 |
|---|---|---|
| CCL-FR4-1.6 | FR-4 覆铜板 1.6mm | 基材 |
| CCL-FR4-1.0 | FR-4 覆铜板 1.0mm | 基材（多层芯板） |
| CCL-HF-R4350 | 高频覆铜板 RO4350 | 高频/射频基材 |
| CU-FOIL-1OZ | 铜箔 1oz | 外层压合 |
| CU-FOIL-05OZ | 铜箔 0.5oz | HDI 薄铜 |
| PP-1080 / PP-2116 / PP-7628 | 半固化片 1080 / 2116 / 7628 | 层间粘接 |
| DF-PHOTOFILM | 感光干膜 | 图形转移 |
| INK-SR-GREEN | 阻焊油墨（绿） | 阻焊 |
| CHEM-PTH | 沉铜药水 | 孔金属化 |
| DRILL-03 | 钻针 0.3mm | 机械钻孔 |
| PCB-CORE-4L | 4层内层芯板 | 半成品 |
| **PCB-4L-FR4** | 4层 FR-4 印制板 | 成品 |
| **PCB-6L-HDI** | 6层 HDI 板（盲埋孔/阻抗控制） | 成品 |
| **PCB-FPC-2L** | 2层 FPC 软板 | 成品 |

### 3.2 客户 Customer（3 家）

华芯通信设备（通信）、驰远汽车电子（汽车电子）、智控工业自动化（工控）。

### 3.3 工序链 Operation（11 道）

开料 → 钻孔 → 沉铜板电 → 图形转移 → 蚀刻 → 阻焊 → 表面处理(ENIG/HASL/OSP)
→ 成型(锣板/V-cut) → 电测 → FQC → 包装

### 3.4 多层 BOM（层叠结构）

| BOM | 成品 | 主要用料 |
|---|---|---|
| BOM-PCB-4L-FR4-001 | PCB-4L-FR4 | CCL-FR4-1.0 + PP-2116 + CU-FOIL-1OZ + INK-SR-GREEN + DRILL-03 |
| BOM-PCB-6L-HDI-001 | PCB-6L-HDI | CCL-HF-R4350 + PP-1080 + CU-FOIL-05OZ + PCB-CORE-4L |
| BOM-PCB-FPC-2L-001 | PCB-FPC-2L | CCL-FR4-1.0 + DF-PHOTOFILM + INK-SR-GREEN |

### 3.5 工单 Work Order（6 张）

按 3.3 工序链建，**保留异常样本**：交期倒挂（expected_delivery_date 早于
planned_start_date）、Cancelled 与 Not Started 混合，供交期预警与异常归因使用。

### 3.6 销售订单 Sales Order（4 张）

带 PCB 型号、层数、板厚、铜厚、表面处理、阻抗要求（写入行项目 description），
交期覆盖「逾期 / 今日到期 / 临期 / 正常」四种情形。

### 3.7 质量检验 Quality Inspection（4 条）

缺陷代码：开路/短路、孔偏、蚀刻不净、阻焊偏移、阻抗超差；
带 4M1E 参数与 sample_size，供 RAG 归因与 8D 语料使用。

### 3.8 仓库 Warehouse

原材料仓、覆铜板仓、在制品 WIP 仓、成品仓、化学品仓（已存在则不新建）。

## 四、造数脚本规格

`scripts/seed_pcb_data.py`，纯标准库：

- **默认 dry-run**，只打印 `[PLAN]`，不写任何数据；`--apply` 才实际写入。
- **幂等**：每类单据用业务键 `filters` 先查，存在则 `[SKIP]`；可反复重跑只补缺失项。
- **逐条如实报告**：`[OK] / [SKIP] / [FAIL]`，失败带 HTTP 状态码与响应体片段，
  绝不用"服务不可用"兜底；末尾汇总 plan/created/skipped/failed。
- **不删除旧 TWS 样本**：以 `PCB-` / `CCL-` / `PP-` 等前缀区分，
  旧数据保留作对照组与回滚余地；如需清理另行显式操作（破坏性，本轮不执行）。
- 顺序：主数据(Item/Customer/Operation/Warehouse) → BOM → 订单 → 工单 → 质检。
  Quality Inspection 依赖额外主数据，失败不影响前序已成功数据，按响应体补齐后重跑即可。

## 五、可复现命令与预期输出

```bash
PY="C:/Users/Windows/.workbuddy/binaries/python/versions/3.13.12/python.exe"

"$PY" scripts/seed_pcb_data.py            # 预演，不写入
"$PY" scripts/seed_pcb_data.py --apply    # 实际写入（可重复执行）
"$PY" -m unittest discover -s tests -v   # 契约 + PCB 数据验收
```

**dry-run 预期**：打印 16 项物料、3 家客户、11 道工序、3 张 BOM、
4 张订单、6 张工单、4 条质检的 `[PLAN]` 行，末尾 `created=0`。
**`--apply` 预期**：`[OK]/[SKIP]` 逐条列出，`failed=0`（若质检因主数据失败，
按 `[FAIL]` 中的响应体原因补齐后重跑）。
**验收预期**：`test_pcb_data.py` 全部通过，能回查到真实 PCB 型号、工序名与缺陷代码。

## 六、验收标准（能变红）

`tests/test_pcb_data.py` 断言：
1. 真实 PCB 成品型号 `PCB-4L-FR4` / `PCB-6L-HDI` 在 ERP 可回查（正面取证）；
2. PCB 工序链 ≥ 10 道且包含「钻孔」「蚀刻」「电测」；
3. BOM 层叠用料可回查，`get_count("BOM") >= 3` 且新增数正确（跨路径核对）；
4. 至少一条 Quality Inspection 带 PCB 缺陷代码；
5. 对照组：旧 TWS 样本仍可查（证明不是服务挂掉导致的假绿）。

**未导入数据前，这些断言会真实 FAIL 并给出「请先执行 --apply」的原因** —— 这是刻意保留的门槛。
实测：造数前 17 条测试中 6 条 PCB 验收变红，阶段一 10 条契约测试与对照组仍绿；
`--apply` 后 17 条全绿。

## 七、实测坑记录（造数过程中真实踩到，已修进脚本）

| 现象 | 根因 | 处理 |
|---|---|---|
| 工单 6 张 417「BOM...未提交」 | POST 创建的 BOM 是草稿(docstatus=0)，工单要求已提交 | `ensure_submitted()` 走 `/api/method/frappe.client.submit` |
| 质检 4 条 417 CancelledLinkError | 引用的 `MAT-STE-2026-00001` 已取消(docstatus=2) | 改用已提交的 `MAT-STE-2026-00002` |
| 质检 description 被覆盖成物料描述 | `item_code` 联动带出 Item.description | 缺陷代码改存独立字段 `remarks`，`ensure_remarks()` 幂等补齐 |
| dry-run 误报 6 个工单 FAIL | 预演未创建 BOM，依赖缺失不算失败 | dry-run 下输出 `[PLAN] (依赖 BOM 待创建)` |
| 工单 status 全部 Draft（无 Cancelled） | status 由系统重算；提交触发连锁校验：wip_warehouse → fg_warehouse → 每个 required_item 的 source_warehouse | **M0 不硬凑状态机**；异常样本改用真实可回查的「交期倒挂」 |

**明确未达成项（如实记录）**：新建的 6 张 PCB 工单为 Draft 状态，
未做 submit/cancel，因此**没有 Cancelled 状态样本**。原因见上表最后一行的连锁校验，
处理它属于 ERPNext 业务配置而非数据改造，M0 阶段止损。
异常归因演示改用交期倒挂（expected_delivery_date 早于 planned_start_date）与
质检 Rejected 记录，两者均已可回查。

## 八、造数结果（2026-12-18 实测）

```
汇总: plan=50  created=40(首轮) +10(补跑)  submitted=3  skipped=50  failed=0
```

数据现状：Item 39 / Customer 6 / Sales Order 10 / BOM 10 / Work Order 14 /
Quality Inspection 4 / Operation 12 / Warehouse 8 / Item Price 20。
旧 TWS 样本保留作对照组。
`seed_pcb_data.py` 幂等，重跑输出 `created=0 skipped=50 failed=0`。
