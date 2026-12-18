# PCB 制造业 ERP AI 中台 · 最终交付

> **一句话**：不改造、不替换存量 ERPNext，以「AI 中台」外挂方式把 ERP 里的数据变成
> 能问、能解释、能出报告、能安全写草稿的智能体能力。品级 **B+ 工程级作品集**。
> 已完成 M0→M8 全链路：**57 条单测 OK + 21 条 HTTP 端到端全通过 + 10 张表对账一致**。

---

## 演示视频与界面一览

[![点击播放完整演示视频 · 4 分 13 秒 / 17 段 / 中文男声讲解](screenshots/00_演示视频封面.jpg)](https://github.com/yuanyunjia2020/pcb-erp-ai-console-YJ/blob/main/demo/CU-TRACE_完整演示_配音.mp4)

> 封面由视频的 4 张真实关键帧拼成。视频为 **LIVE 模式真实调 API** 录制：先讲平台定位与受众，
> 再逐个模块演示「能做什么」。点封面进 GitHub 视频页后可用「View raw」在线播放，
> 也可 [直接打开 / 下载 MP4](https://github.com/yuanyunjia2020/pcb-erp-ai-console-YJ/raw/main/demo/CU-TRACE_完整演示_配音.mp4)，
> 或查看 [解说稿](docs/16_演示视频解说稿.md)。

**界面总览 · CU-TRACE 铜蚀刻控制台**

![控制台总览](screenshots/01_控制台总览.png)

| 问数沙箱：真实单据号 + 可回查 SQL + 依据等级 | 智能体：LLM 中文结论与可观测 trace |
|---|---|
| ![问数沙箱](screenshots/02_问数沙箱_可回查SQL.png) | ![智能体叙述与 Trace](screenshots/03_智能体叙述与Trace.png) |

**受控写回与作者署名**

![受控写回与署名](screenshots/04_受控写回与署名.png)

---

## 一、最终成果

| 能力 | 实现 | 可演示效果 |
|---|---|---|
| 只读对接 | `ErpPort` + `FrappeRestAdapter`，API Key token | 真实 ERPNext v16.63.0，10 类 DocType，未改动 ERP 容器 |
| NL2SQL 沙箱 | `sandbox/` 5 文件、26 条意图模板 | 「查一下逾期订单」→ 真实订单号 + 可回查 SQL + 依据等级 |
| 数据对账 | REST → SQLite 只读副本 + `_sync_log` | 接口计数 == 查询引擎计数，10/10 一致 |
| 5 类智能报告 | `reports/generator.py` | 交期风险 / 良率品质 / 成本报价 / 在制品工单 / 异常归因 |
| 工艺知识 | `knowledge/` 本体 + 语料 + BM25 | E1 实测数据与 E3 经验规则分级，4M1E/8D/FMEA 候选根因 |
| 自研 Agent | `agent/orchestrator.py` + 5 个受控工具 + `llm_client.py` | 意图路由、工具调用、trace 可观测、越权降级；`qwen4-max` LLM 编译 SQL 与结论复述 |
| API 服务 | `application/` 15 端点 | 401/403/422 全覆盖，非 2xx 带原因；`/api/agent/llm/status` 真实探测 |
| 工作台 | `frontend/index.html`（144 KB 自包含） | 「CU-TRACE 铜蚀刻控制台」工业 HMI 设计：深色仪表 + 产线总览英雄区（走线示波 + 真值 KPI + LED 状态灯）+ MOD.01~06 模块编号；6 视图；来源引用 / 依据等级 / 降级提示可视；LIVE+DEMO 双模式；tab 语义 + URL 状态 + 合规补齐 |
| 受控写回 | 草稿→审批→审计状态机 | 职责分离、无审批直写被拒，默认总开关关闭 |

**三条硬边界**：越权判定只在服务端（不在提示词/画布）；只读优先，写回必须审批；
负面结论必配对照组。

---

## 二、可复现命令与预期输出

```bash
cd pcb-erp-ai
PY="C:/Users/Windows/.workbuddy/binaries/python/envs/default/Scripts/python.exe"
"$PY" -m pip install -r requirements.txt

# 凭据（复制 .env.example 为 .env，或直接导出）
export ERP_API_KEY=<key> ERP_API_SECRET=<secret>
export APP_TOKENS="demo-manager:Manager,demo-sales:Sales,demo-quality:Quality,demo-prod:Production"
# LLM 接入（可选；不配置则全程离线规则编译器）
export QWEN_API_KEY=<key> QWEN_MODEL=qwen4-max
export ERP_AI_LLM_COMPILER=llm

# 1) 同步只读副本并逐表对账
"$PY" scripts/sync_replica.py
# 预期：合计 10 张表，一致 10，不一致 0 / [OK] 接口计数 == 查询引擎计数

# 2) 全套单测
"$PY" -m unittest discover -s tests -v
# 预期：Ran 57 tests ... OK（含 test_llm.py 11 条，全程 FakeLLM 不打网络）

# 3) 起服务
uvicorn application.main:app --host 127.0.0.1 --port 8787
# 浏览器打开 http://127.0.0.1:8787/ （工作台）或 /docs（OpenAPI）

# 4) HTTP 端到端验收（另开终端）
"$PY" scripts/verify_api.py
# 预期：合计 21 条，通过 21，失败 0 / [OK] HTTP 端到端验收全部通过

# 5) LLM 接入端到端取证
"$PY" scripts/verify_llm.py
# 预期：probe reachable=True；3/3 问句 intent=llm；Agent llm.narrated=True；越权对照组成立

# 6) 重新生成前端快照（数据变化后）
"$PY" scripts/build_frontend.py
# 预期：[OK] 生成 frontend/index.html；快照 10 问数 / 5 报告 / 4 知识 / 4 对话 / 8 草稿 / 10 对账行 + 英雄区真值

# 7) 一键复现（离线默认，保证零额度依赖）
bash scripts/verify.sh

# 8) 录制 LIVE 模式完整演示视频（真实调 API，17 段字幕，按旁白时长停留）
"$PY" scripts/record_demo.py
# 预期：VIDEO_OK ... demo/CU-TRACE_完整演示.webm（约 4 分 13 秒 / 1600x1000 / 25fps）
# 需先起服务（第 3 步）；首次运行需 python -m playwright install ffmpeg（仅装到 playwright 本地目录）
# 脚本同时输出 demo/_raw/steps.json（每步时间戳），供第 9 条对齐旁白

# 9) 给演示视频加中文讲解旁白（按每步时间戳对齐，输出 webm + mp4）
"$PY" -m pip install edge-tts imageio-ffmpeg
"$PY" scripts/add_narration.py
# 预期：WEBM_OK ... / MP4_OK ...，17 段旁白（docs/16 解说稿，男声 YunxiNeural / +0%）；
#       record_demo.py 的 PAUSE 按旁白时长设画面停留，语音不加速、不重叠；
#       MP4 为 H.264 + AAC，WebM 为 VP8 + Opus，均 1600x1000 / 25fps / 约 253s
```

**LLM 状态探测**：`curl -s -H "X-App-Token: demo-manager" http://127.0.0.1:8787/api/agent/llm/status`
返回 `probe.reachable` / `http_status` / `error_type` 与编译器类型；欠费等上游错误带原文返回，不吞。

**离线看效果**：直接用浏览器打开 `frontend/index.html`（DEMO 模式，内嵌真实数据快照，无需起服务）。
**实时看效果**：起服务后访问 `http://127.0.0.1:8787/`（LIVE 模式，实时调 API）。

### 单条接口示例

```bash
curl -s -X POST http://127.0.0.1:8787/api/ask \
  -H "X-App-Token: demo-manager" -H "Content-Type: application/json" \
  -d '{"question":"查一下逾期订单"}'
# 返回含 sql / rows / narrative / sources / evidence_level / degraded 的完整答案

curl -s -X POST http://127.0.0.1:8787/api/ask \
  -H "X-App-Token: demo-sales" -H "Content-Type: application/json" \
  -d '{"question":"工单状态统计"}'
# 预期 403 {"detail":"角色 'Sales' 无权查询表 'work_order'...","type":"data_scope_denied"}
# 对照组：换 "订单状态分布" 返回 200，证明不是服务挂掉导致的假绿
```

---

## 三、设计理由（关键取舍）

1. **REST → SQLite 只读副本 → 真 SQL**：不直连生产库、不改动 ERP 容器；
   副本是派生物可重建；真 SQL 可审计可单测；行数能与 `get_count` 交叉核对。
   副本连接强制 `mode=ro` + `PRAGMA query_only`。
2. **sql_guard 是服务端最后一道门**：LLM/提示词层永远不可信。
   表∈角色范围∩白名单，逐 identifier 白名单，仅单段 SELECT，强制 LIMIT。
3. **规则编译器优先，LLM 可插拔且已实装**：默认 `RuleCompiler` 保证零额度依赖、可复现、可单测；
   `ERP_AI_LLM_COMPILER=llm` 切到 `LLMCompiler`（`qwen4-max`，OpenAI 兼容端点）。
   LLM 产物先 `validate_structure` 自检、再 `validate(sql, role)` 判越权，不参与权限判定；
   失败带真实原因（如欠费 `Arrearage`）自动降级到规则编译器，不假装成功。
   报告固定走规则引擎（口径稳定、避免 19 次 LLM 调用），问数与 Agent 对话才走 LLM。
4. **自研 Agent 而非 Dify**：画布是黑盒，进不了 unittest，且会把权限外移。
   详见 `docs/00` 第六节技术选型决策。
5. **E1/E2/E3 分级**：实测数据、聚合推断、经验规则/降级严格区分，不把经验当事实。
6. **失败如实给原因**：`SqlGuardError`→403 `data_scope_denied`，
   `WriteBackDisabled`→403 `writeback_disabled`，`KeyError/ValueError`→422，均带 detail。
7. **写端口与只读端口完全隔离**：`WritableErpPort` 独立定义，字段白名单 +
   总开关 + 已审批草稿三者齐备才可能落库。

---

## 四、证据摘要

- `57 tests OK`（契约 10 / PCB 数据 7 / 沙箱 11 / 知识报告 7 / 编排 6 / 草稿 5 / LLM 11）
- `21/21` HTTP 端到端：401/403/422/200 覆盖、越权对照组、正面证据、前端可达
- LLM 接入：`qwen4-max` probe 200、3/3 问句由 LLM 编译、Agent 叙述 `narrated=true`、
  越权对照组仍由服务端拦截（`scripts/verify_llm.py` 可复现）
- 对账 `10/10`：Item 39 / Item Price 20 / Work Order 14 / BOM 10 / Sales Order 10 /
  Warehouse 8 / Customer 6 / Operation 12 / Quality Inspection 4 / Stock Entry 2
- 造数前 6 条 PCB 验收真实变红 → `--apply` 后全绿（门槛有效）
- 过程中修掉 7 类真实缺陷，逐条记录在 `docs/15`

---

## 五、已知限制（不假绿）

- 6 张 PCB 工单仍为 Draft，无 Cancelled 样本（ERPNext 提交校验连锁，M0 止损）；
  异常归因改用真实可回查的交期倒挂与质检 Rejected。
- 质检仅 4 条、库存单据 2 条，良率/成本报告属演示口径，不代表生产统计。
- M8 未向真实 ERP 写回（成功路径用 `FakeWritable` 单测验证）；写回总开关默认关闭。
- LLM 已接入但**非必需件**：不配 `QWEN_API_KEY` 即全程离线规则编译器；LLM 编译会
  自行加过滤条件（如 `docstatus=1`）造成口径漂移，报告不走 LLM 正是为避免此问题。
  账户欠费时按真实错误类型降级，不会伪造成功。
- 前端为演示级单文件，非 Vue3 工程化；DEMO 模式越权为离线近似展示，真实判定在服务端。
- B+ 明确排除：APS/图纸解析/MES、多租户、OAuth2 登录、限流、压测、真实用户验收。

详见 `docs/需求落地差距与待办清单.md`。

---

## 六、文档索引

| 文档 | 内容 |
|---|---|
| `docs/00` | 总体目录、WBS、品级定档、技术选型决策 |
| `docs/01` | 12 条 FR、8 条 BR、退出条件 |
| `docs/02` | ERP 对接规格、DocType 字典、实测坑 |
| `docs/03` | M0 PCB 数据改造规格 |
| `docs/04` | 分层架构、端口适配器、数据流、五条硬边界、LLM 接入边界 |
| `docs/05` | NL2SQL 沙箱设计、26 条意图、依据等级、LLM 编译器实装 |
| `docs/06` | 知识库与工艺图谱 |
| `docs/08` | 前端与交互规格（含「CU-TRACE 铜蚀刻控制台」工业 HMI 设计方向、token 表、英雄区与合规清单） |
| `docs/15` | 测试与验收报告、修掉的缺陷、已知限制 |
| `docs/16` | 演示视频解说稿（男声、先讲平台定位与受众、再逐功能说明「能做什么」） |
| `docs/17` | 上传 GitHub 清单（上传范围、排除项、凭据安全复核） |
| 差距清单 | 进度对齐主载体，G1~G10 全部关闭 |
