# -*- coding: utf-8 -*-
"""Record a full LIVE-mode demo video of the CU-TRACE console.

Every frame is the REAL running service at 127.0.0.1:8787 (LIVE mode calls the
API for real). A fixed caption bar explains each step so the video is watchable
without narration. Playwright's built-in video recorder produces a .webm.

Run:
  python scripts/record_demo.py
"""
from __future__ import annotations

import json
import os
import shutil
import time

from playwright.sync_api import sync_playwright

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT_DIR = os.path.join(ROOT, "demo")
RAW_DIR = os.path.join(OUT_DIR, "_raw")
os.makedirs(RAW_DIR, exist_ok=True)
BASE = "http://127.0.0.1:8787/"
TOTAL = 17

# 每步画面停留 = 对应男声旁白实测时长 + 余量（ms），保证语音不重叠、不用加速。
PAUSE = [15400, 13500, 11200, 12700, 17100, 9600, 9800, 14000, 10800,
         13300, 10200, 8300, 14100, 17100, 16900, 15600, 6200]

CAPTION_CSS = """
#demoCap{position:fixed;left:0;right:0;bottom:0;z-index:99999;
  background:linear-gradient(90deg,rgba(8,12,16,.97),rgba(14,20,26,.93));
  border-top:2px solid #e8a33d;padding:13px 26px 15px;
  font-family:'Microsoft YaHei','Segoe UI',sans-serif;color:#e9eef2;
  display:flex;align-items:center;gap:16px;box-sizing:border-box;}
#demoCap .no{font:700 13px/1 Consolas,monospace;color:#0b0f13;
  background:#e8a33d;padding:8px 10px;border-radius:3px;letter-spacing:1px;white-space:nowrap;}
#demoCap .tx{font-size:17px;line-height:1.5;letter-spacing:.3px;}
#demoCap .tag{margin-left:auto;font:600 12px/1 Consolas,monospace;
  color:#7fd6c8;border:1px solid #34564f;padding:7px 10px;border-radius:3px;white-space:nowrap;}
"""


def main() -> int:
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge", headless=True)
        ctx = browser.new_context(
            viewport={"width": 1600, "height": 1000},
            record_video_dir=RAW_DIR,
            record_video_size={"width": 1600, "height": 1000},
            device_scale_factor=1,
        )
        page = ctx.new_page()
        t0 = time.monotonic()          # video t=0 is (approximately) new_page()
        steps_log: list[dict] = []
        page.set_default_timeout(20000)
        page.goto(BASE, wait_until="domcontentloaded")
        page.wait_for_function(
            "()=>{const e=document.getElementById('modeBadge');"
            "return e && e.textContent.indexOf('LIVE')>=0;}", timeout=20000)
        # wait for boot()'s first real /api/ask to finish
        page.wait_for_function(
            "()=>{const e=document.getElementById('askOut');"
            "return e && !e.querySelector('.spin') && e.textContent.trim().length>20;}",
            timeout=25000)
        page.add_style_tag(content=CAPTION_CSS)
        page.evaluate("""()=>{const d=document.createElement('div');d.id='demoCap';
          d.innerHTML='<span class="no"></span><span class="tx"></span>'
            +'<span class="tag">CU-TRACE / LIVE DEMO</span>';
          document.body.appendChild(d);}""")

        step = [0]

        def setcap(text: str, tag: str | None = None) -> None:
            """Update the caption immediately, before any long operation."""
            step[0] += 1
            page.evaluate("""(a)=>{const e=document.getElementById('demoCap');
              e.querySelector('.no').textContent=a[0];
              e.querySelector('.tx').textContent=a[1];
              if(a[2]) e.querySelector('.tag').textContent=a[2];}""",
                ["STEP %02d / %d" % (step[0], TOTAL), text, tag])
            steps_log.append({"step": step[0], "t": round(time.monotonic() - t0, 2),
                              "text": text, "tag": tag})

        def pause() -> None:
            """Hold the frame long enough for this step's narration."""
            page.wait_for_timeout(PAUSE[step[0] - 1])

        def cap(text: str, tag: str | None = None) -> None:
            setcap(text, tag)
            pause()

        def scroll_top() -> None:
            page.evaluate("()=>window.scrollTo({top:0,behavior:'smooth'})")
            page.wait_for_timeout(900)

        def view(v: str, tag: str) -> None:
            page.evaluate("(v)=>showView(v)", v)
            page.wait_for_timeout(400)
            page.evaluate("""()=>{const e=document.querySelector('.view.on');
              if(e){const y=e.getBoundingClientRect().top+window.scrollY-100;
                window.scrollTo({top:Math.max(0,y),behavior:'smooth'});}}""")
            page.wait_for_timeout(1000)
            return tag

        def ask(q: str) -> None:
            page.evaluate("(q)=>doAsk(q)", q)
            page.wait_for_function(
                "()=>{const e=document.getElementById('askOut');"
                "return e && !e.querySelector('.spin') && e.textContent.trim().length>20;}",
                timeout=25000)
            page.wait_for_timeout(600)

        def role(token: str) -> None:
            page.select_option("#roleSel", token)
            page.evaluate("()=>onRole()")
            page.wait_for_timeout(300)

        # ===== 第一部分：平台是什么、面向谁（对应 docs/16 段 1~3）=====
        scroll_top()
        cap("平台定位：不改造、不替换存量 ERP，只在旁边外挂一层 AI 中台，把 ERP 数据变成能问、能解释、能出报告的能力",
            "PCB 制造业 / ERP 智能中台")
        cap("面向谁：生产与计划管理、销售与客服、质量与工艺工程师——不懂数据库查询语言，也不用记 ERP 表结构",
            "三类使用者")
        cap("一句话价值：过去找信息部排期做报表，现在说人话就能问，且每条答案都能回查真实单据号",
            "可回查 / 可审计")

        # ===== 第二部分：逐个功能讲「能做什么」=====
        # 模块一 问数沙箱（段 4~6）
        view("ask", "MOD.01")
        cap("MOD.01 问数沙箱｜能做什么：用大白话查订单、工单、物料、质检，大模型现场编译成查询语句",
            "MOD.01 / 问数沙箱")
        setcap("查一下逾期订单 → 现场编译，返回两张真实订单 + 可回查语句 + 依据等级（实测 / 聚合推断 / 经验规则三档）",
               "intent=llm / E1")
        ask("查一下逾期订单")
        pause()
        setcap("换一种问法也无需提前配模板：工单状态统计自动变成按状态分组的聚合查询",
               "3/3 问句由 LLM 编译")
        ask("工单状态统计")
        pause()

        # 安全能力：越权与对照组（段 7~8）
        role("demo-sales")
        setcap("越权：切到销售角色问同一句工单统计，被服务端直接拦下，并且把原因说清楚",
               "403 data_scope_denied")
        ask("工单状态统计")
        pause()
        setcap("对照组：销售查自己范围内的订单正常放行，两条一起看才能证明不是系统坏了",
               "200 OK / 对照组成立")
        ask("订单状态分布")
        pause()
        role("demo-manager")

        # 模块二 智能报告（段 9~10）
        view("report", "MOD.02")
        setcap("MOD.02 智能报告｜能做什么：交期风险、良率品质、成本报价、在制品工单、异常归因，一共五类",
               "MOD.02 / 5 类报告")
        page.evaluate("()=>doReport('delivery_risk')")
        page.wait_for_function(
            "()=>{const e=document.getElementById('reportOut');"
            "return e && !e.querySelector('.spin') && e.textContent.trim().length>20;}",
            timeout=15000)
        pause()
        setcap("来源引用、依据等级、降级提示全部摆在明面上；报告固定走规则引擎，口径稳定",
               "报告 / 0.03s")
        pause()

        # 模块三 智能体（段 11~12）
        view("agent", "MOD.03")
        setcap("MOD.03 自研智能体｜能做什么：听懂意图、调用受控工具，再把结果复述成一段中文结论",
               "MOD.03 / Agent")
        page.evaluate("()=>doChat('查一下逾期订单')")
        try:
            page.wait_for_function(
                "()=>{const e=document.getElementById('chatBox');"
                "return e && e.textContent.indexOf('SAL-ORD-2026-00006')>=0;}",
                timeout=18000)
        except Exception:
            pass
        pause()
        setcap("执行轨迹全程可观测：从路由到工具，再到大模型叙述，每一步都看得到",
               "qwen4-max / 叙述增强")
        pause()

        # 模块四 工艺知识（段 13）
        view("knowledge", "MOD.04")
        setcap("MOD.04 工艺知识检索｜能做什么：按缺陷现象检出四 M 一 E、八 D、失效模式分析等候选根因并分级",
               "知识库 / 依据等级")
        page.evaluate("()=>doKn('开路短路缺陷 4M1E 归因')")
        pause()

        # 模块五 副本对账（段 14）
        view("sync", "MOD.05")
        cap("MOD.05 副本对账｜能做什么：只读副本与 ERP 接口逐表核对，十张表一百二十五行一致，接口计数 == 查询引擎计数",
            "10 / 10 一致")

        # 模块六 受控写回（段 15）
        view("draft", "MOD.06")
        setcap("MOD.06 受控写回｜能做什么：草稿、审批、审计三步，职责分离，无审批直写被拒（此处为演示态，总开关默认关闭）",
               "演示态 / 默认关闭")
        page.evaluate("()=>draftDemo('create')")
        page.wait_for_timeout(700)
        page.evaluate("()=>draftDemo('approve')")
        pause()

        # ===== 第三部分：收尾（段 16~17）=====
        scroll_top()
        cap("收尾：AI 是可插拔增强件——接上问法更自由、答案会解释；不接离线也能跑；越权判定始终在服务端",
            "AI 可插拔 / 边界不放松")
        cap("演示完毕 · 铜蚀刻控制台 · 作者：袁云佳", "END OF DEMO")

        video = page.video
        ctx.close()          # finalises recording
        raw = video.path()
        browser.close()

    dst = os.path.join(OUT_DIR, "CU-TRACE_完整演示.webm")
    shutil.copyfile(raw, dst)
    with open(os.path.join(RAW_DIR, "steps.json"), "w", encoding="utf-8") as f:
        json.dump({"video": dst, "steps": steps_log}, f, ensure_ascii=False, indent=2)
    print("VIDEO_OK", dst, os.path.getsize(dst), "bytes", "steps=", step[0])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
