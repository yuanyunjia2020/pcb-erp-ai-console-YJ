# 17 · 上传 GitHub 清单（待确认后执行）

> 状态：**仅整理，未上传**。确认后按本清单执行。
> 目标账号：`yuanyunjia2020`（作者：袁云佳）。账号下现有 2 个公开作品集仓库
> （`yuanfeng-company-site`、`crossborder-agent-console-YJ`），**无 PCB 相关仓库，故本次为新建仓库**。

## 0 · 待确认事项

| # | 事项 | 建议 |
|---|---|---|
| 1 | 仓库名 | `pcb-erp-ai-console-YJ`（与既有 `crossborder-agent-console-YJ` 命名风格一致） |
| 2 | 可见性 | 公开（既有作品集仓库均为 public） |
| 3 | 视频份数 | 只传 MP4（推荐，约 18MB）／MP4+WebM 两份（约 45MB） |
| 4 | 仓库描述 | 作者：袁云佳。个人 demo 作品｜PCB 制造业 ERP 智能中台：外挂只读副本 + 服务端越权判定 + LLM 编译问数 + 自研 Agent + 5 类智能报告，附完整演示视频与解说稿。非生产系统。 |

---

## 1 · 上传清单（约 78 个文件，约 18MB 起）

### A. 根目录配置与入口（7）
- [ ] `README.md`（9.8KB，交付说明与 9 条复现命令）
- [ ] `requirements.txt`
- [ ] `Dockerfile`
- [ ] `docker-compose.yml`
- [ ] `.gitignore`
- [ ] `.env.example` — **脱敏样例，必传**（只有空值占位，无真实凭据）
- [ ] `smoke.py`

### B. 全部代码（约 43 个源文件）
| 目录 | 文件数 | 内容 |
|---|---|---|
| `agent/` | 4 | `llm_client.py` `orchestrator.py` `tools.py` `__init__.py` |
| `application/` | 4 | `main.py` `service.py` `auth.py` `__init__.py` |
| `erp_ai/` | 7 | `erpnext_adapter.py` `writable_port.py` `draft_approval.py` `erp_port.py` `guard.py` `whitelist.py` `__init__.py` |
| `sandbox/` | 6 | `nl2sql.py` `sql_guard.py` `schema_registry.py` `query_engine.py` `replica.py` `__init__.py` |
| `knowledge/` | 4 | `corpus.py` `ontology.py` `retriever.py` `__init__.py` |
| `reports/` | 2 | `generator.py` `__init__.py` |
| `scripts/` | 8 | `add_narration.py` `build_frontend.py` `record_demo.py` `seed_pcb_data.py` `sync_replica.py` `verify.sh` `verify_api.py` `verify_llm.py` |
| `frontend/` | 2 | `index.html`（144KB 成品页）`template.html`（45KB 源头） |
| `tests/` | 8 | `__init__.py` + 7 个 `test_*.py` |

### C. 文档（11）
- [ ] `docs/00_总体目录与任务清单.md` `01_需求与验收标准.md` `02_ERP对接规格.md`
- [ ] `docs/03_PCB数据改造规格.md` `04_架构设计.md` `05_NL2SQL沙箱设计.md`
- [ ] `docs/06_知识库与图谱设计.md` `08_前端与交互规格.md` `15_测试与验收报告.md`
- [ ] `docs/16_演示视频解说稿.md` `需求落地差距与待办清单.md`
- [ ] 本清单 `docs/17_上传GitHub清单.md`

### D. 演示视频
- [ ] `demo/CU-TRACE_完整演示_配音.mp4` — **15.1MB，主交付**（4分13秒 / 17段 / 男声 / 带描述，H.264+AAC）
- [ ] `demo/CU-TRACE_完整演示_配音.webm` — 27.3MB 备选（VP8+Opus，待确认项 3）

### E. 精选截图（新建 `screenshots/` 目录，4 张，重命名后上传，约 2MB）
| 目标文件名 | 来源 | 画面（已逐张确认） |
|---|---|---|
| `01_控制台总览.png` | `data/frontend_shot.png` | 干净整页、无字幕，适合作 README 主图 |
| `02_问数沙箱_可回查SQL.png` | `demo/_raw/final_50.png` | 逾期订单真实单据 + 可回查 SQL + 来源引用 + E1 依据等级 |
| `03_智能体叙述与Trace.png` | `demo/_raw/chk_58.png` | LLM 中文结论 + `trace: route:ask_data → tool:ask_data_archive → llm:qwen4-max narrated` |
| `04_受控写回与署名.png` | `demo/_raw/final_250.png` | 草稿→审批→审计状态机 + 收尾「作者：袁云佳」 |

---

## 2 · 明确排除（含理由）

| 排除项 | 体积 | 理由 |
|---|---|---|
| **`.env`** | 850B | **安全红线**：含真实 ERP API Key/Secret 与 Qwen API Key。`.gitignore` 已排除，绝不上传 |
| `demo/_raw/` 全部 | 133MB | 录制中间产物：`page@*.webm` 原始录屏、`tts/*.wav|mp3` 旁白分片、抽帧 PNG、`narration.wav`(24MB)、`steps.json`、音频取证 wav |
| `demo/CU-TRACE_完整演示.webm` | 24.9MB | 旧版无配音视频，已被配音版替代 |
| `data/replica.db` 等 | 397KB | 运行期产物，已由 `.gitignore` 排除；可由 `scripts/seed_pcb_data.py` + `sync_replica.py` 重建，不影响复现 |
| `*.miora` | <1KB×3 | WorkBuddy 媒体标记二进制，非项目内容 |
| `__pycache__/`、`*.pyc` | 27KB | Python 缓存，已由 `.gitignore` 排除 |

**凭据复查结论（已执行）**：全仓库扫描 `sk-…`、真实 API Key/Secret、`Authorization: token` 硬编码，
命中项仅为 README 与 docs 中的 `<key>` / `<secret>` 占位符，**无真实凭据泄露**。真实凭据只存在于 `.env`。

**一处如实说明**：`scripts/add_narration.py` 复现配音需要 `demo/_raw/steps.json`，该文件属中间产物不传；
README 第 9 条已写明顺序（先跑 `record_demo.py` 生成时间戳，再 `add_narration.py` 合成），不影响主链路复现。

---

## 3 · 体积与限制核对

| 组合 | 合计 |
|---|---|
| 代码 + 文档 + 配置 + 前端 | ≈ 0.75MB |
| 截图 4 张 | ≈ 2MB |
| 视频（仅 MP4） | 15.1MB |
| **推荐合计** | **≈ 18MB** |
| 若加 WebM | ≈ 45MB |

GitHub 单文件上限 100MB、仓库建议 < 1GB，本清单均远低于限制，无需 Git LFS。

## 4 · 确认后执行步骤（本轮不执行）
1. 新建仓库（名称/可见性按第 0 节确认结果）
2. 本地 `git init` → 按清单复制/筛选文件 → 建 `screenshots/` 并重命名 4 张截图
3. 提交前二次核验 `.env` 未被纳入、无真实凭据
4. `git commit` → `push` → 回报仓库链接与逐项文件数
