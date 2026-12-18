# -*- coding: utf-8 -*-
"""Add an aligned Chinese narration track to the recorded demo video.

Prereqs (one-time):
  pip install edge-tts imageio-ffmpeg
Produces (from scripts/record_demo.py):
  demo/CU-TRACE_完整演示.webm   +   demo/_raw/steps.json
Outputs:
  demo/CU-TRACE_完整演示_配音.webm   (video copy + libopus audio)
  demo/CU-TRACE_完整演示_配音.mp4    (libx264 + aac, most compatible)

Each spoken line is placed at the exact second its caption appeared, compressed
with atempo if it would overrun the next step. Long silent gaps (e.g. waiting on
a slow LLM call) are filled with short bridging lines so narration never goes
quiet for ~25 seconds.
"""
from __future__ import annotations

import asyncio
import json
import os
import subprocess
import wave

import numpy as np
import edge_tts
import imageio_ffmpeg

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEMO = os.path.join(ROOT, "demo")
RAW = os.path.join(DEMO, "_raw")
TTS = os.path.join(RAW, "tts")
os.makedirs(TTS, exist_ok=True)
FF = imageio_ffmpeg.get_ffmpeg_exe()
VOICE = "zh-CN-YunxiNeural"   # 云希，男声，自然口语向；避免女声播报腔
RATE = "+0%"                  # 不再加速，去掉赶节奏导致的生硬感
SR = 48000

NARRATION = [
    "这是一套给 PCB 制造企业用的 ERP 智能中台。它不改造，也不替换原有的 ERP 系统，"
    "只是在旁边外挂一层，把 ERP 里的数据，变成能问、能解释、能出报告的能力。",
    "它主要面向三类人：生产和计划管理人员、销售和客服、还有质量与工艺工程师。"
    "这些人不懂数据库查询语言，也不需要记住 ERP 的表结构。",
    "过去要查一张报表，得找信息部排期。现在用平时说话的方式问就行。"
    "而且每一条答案，都能回查到真实的单据号。",
    "先看第一个模块，问数沙箱。用大白话就能查订单、工单、物料和质检数据，"
    "大模型会现场把问题编译成查询语句。",
    "比如问一句，查一下逾期订单。系统立刻返回两张真实订单，还附上能回查的查询语句和依据等级。"
    "等级分成实测数据、聚合推断、经验规则三档，不会把推测当成事实。",
    "换一种问法，也不需要提前配好模板。问工单状态统计，就自动变成按状态分组的聚合查询。",
    "这里有个关键点。切到销售角色，再问同一句工单统计，会被服务端直接拦下来，并且把原因说清楚。",
    "而销售查自己范围内的订单，正常放行。两条放在一起看，才能证明不是系统坏了。"
    "权限判断只放在服务端，提示词和页面都不参与。",
    "第二个模块，智能报告。它能做交期风险、良率品质、成本报价、在制品工单和异常归因，一共五类报告。",
    "每份报告都把来源引用、依据等级和降级提示摆在明面上。"
    "报告固定走规则引擎，口径稳定，也避免大模型反复调用拖慢速度。",
    "第三个模块，自研的智能体。它负责听懂意图、调用受控工具，再把查询结果复述成一段中文结论。",
    "执行轨迹全程可观测，从路由到工具，再到大模型叙述，每一步都看得到。",
    "第四个模块，工艺知识检索。输入缺陷现象，能检出四 M 一 E、八 D、失效模式分析这类候选根因，"
    "并且把经验规则和实测数据严格分级。",
    "第五个模块，副本对账。数据来自 ERP 的只读接口，落到一份只读副本里，"
    "十张表、一百二十五行逐表核对一致。接口计数和查询引擎计数完全对得上，人工智能查询不碰生产库。",
    "第六个模块，受控写回。要动数据必须走草稿、审批、审计三步，职责分离，"
    "没有审批直接写入会被拒绝。这里展示的是演示态，真实写回的总开关默认关闭。",
    "最后总结一下。人工智能在这里是可插拔的增强件：接上，问法更自由，答案会解释；"
    "不接，离线也能跑。但越权判定始终在服务端，答案始终能回查。",
    "演示完毕。铜蚀刻控制台，作者，袁云佳。",
]

FILLER = [
    "这里可以多看两眼，答案里的每一条单据号，都能回到 ERP 里逐条核对。",
    "整套系统只读优先，人工智能查询不会碰到生产库。",
    "权限判断只放在服务端，提示词和页面都不参与，这条边界始终不放松。",
]


def run(args: list[str]) -> None:
    subprocess.run([FF, "-hide_banner", "-loglevel", "error", *args], check=True)


async def generate(jobs: list[tuple[str, str]]) -> None:
    sem = asyncio.Semaphore(4)

    async def one(path: str, text: str) -> None:
        async with sem:
            await edge_tts.Communicate(text, VOICE, rate=RATE).save(path)

    await asyncio.gather(*(one(p, t) for p, t in jobs))


def read_wav(path: str) -> np.ndarray:
    with wave.open(path, "rb") as w:
        buf = w.readframes(w.getnframes())
    return np.frombuffer(buf, dtype=np.int16).astype(np.float64) / 32768.0


def clip(mp3: str, tag: str, allowed: float) -> np.ndarray:
    """Decode one mp3 to a mono WAV clip, time-compressing it if too long."""
    wav = os.path.join(TTS, "%s.wav" % tag)
    run(["-i", mp3, "-ar", str(SR), "-ac", "1", "-c:a", "pcm_s16le", "-y", wav])
    d = read_wav(wav)
    if len(d) / SR > allowed:
        factor = min(2.0, (len(d) / SR) / allowed)
        fast = os.path.join(TTS, "%s_fast.wav" % tag)
        run(["-i", wav, "-filter:a", "atempo=%.3f" % factor,
             "-ar", str(SR), "-ac", "1", "-c:a", "pcm_s16le", "-y", fast])
        d = read_wav(fast)
    return d


def place(buf: np.ndarray, at: float, d: np.ndarray) -> None:
    start = int((at + 0.35) * SR)
    end = min(len(buf), start + len(d))
    if start < len(buf):
        buf[start:end] += d[:end - start]


def main() -> int:
    with open(os.path.join(RAW, "steps.json"), encoding="utf-8") as f:
        meta = json.load(f)
    video = meta["video"]
    steps = meta["steps"]
    assert len(steps) == len(NARRATION), (
        "step count mismatch: %d vs %d" % (len(steps), len(NARRATION)))
    times = [s["t"] for s in steps]
    print("steps:", len(steps), "first t=", times[0], "last t=", times[-1])

    jobs = [(os.path.join(TTS, "step_%02d.mp3" % i), t)
            for i, t in enumerate(NARRATION, 1)]
    jobs += [(os.path.join(TTS, "fill_%d.mp3" % i), t)
             for i, t in enumerate(FILLER, 1)]
    asyncio.run(generate(jobs))
    print("tts: generated", len(jobs), "clips")

    tail = 12.0
    total = np.zeros(int((times[-1] + tail) * SR), dtype=np.float64)
    report = []
    for i, t in enumerate(times):
        gap = (times[i + 1] - t) if i + 1 < len(times) else tail
        d = clip(os.path.join(TTS, "step_%02d.mp3" % (i + 1)),
                 "step_%02d" % (i + 1), max(1.6, gap - 0.35))
        place(total, t, d)
        report.append((str(i + 1), round(t, 2), round(len(d) / SR, 2), round(gap, 2)))
        silence = gap - len(d) / SR
        if silence > 9:
            # Only bridge the QUIET part after the main line, never overlap it.
            n = min(len(FILLER), int(silence // 8))
            slot = silence / (n + 1)
            voice_end = t + 0.35 + len(d) / SR
            for k in range(n):
                ft = voice_end + (k + 1) * slot
                fd = clip(os.path.join(TTS, "fill_%d.mp3" % (k + 1)),
                          "fill_%02d_%d" % (i + 1, k + 1), max(1.6, slot - 0.4))
                place(total, ft, fd)
                report.append(("fill", round(ft, 2), round(len(fd) / SR, 2), 0))
                print("  filler at %.2fs (silence was %.2fs)" % (ft, silence))

    peak = float(np.max(np.abs(total)))
    if peak > 0.95:
        total *= 0.95 / peak
    wav_out = os.path.join(RAW, "narration.wav")
    with wave.open(wav_out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes((np.clip(total, -1, 1) * 32767).astype(np.int16).tobytes())
    print("narration.wav:", os.path.getsize(wav_out), "bytes")
    for no, t, dur, gap in report:
        print("  %-4s t=%6.2f  voice=%5.2fs  gap=%5.2fs" % (no, t, dur, gap))

    out_webm = os.path.join(DEMO, "CU-TRACE_完整演示_配音.webm")
    out_mp4 = os.path.join(DEMO, "CU-TRACE_完整演示_配音.mp4")
    run(["-i", video, "-i", wav_out, "-c:v", "copy", "-c:a", "libopus",
         "-b:a", "96k", "-shortest", "-y", out_webm])
    print("WEBM_OK", out_webm, os.path.getsize(out_webm))
    run(["-i", video, "-i", wav_out, "-c:v", "libx264", "-crf", "22",
         "-preset", "fast", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k",
         "-movflags", "+faststart", "-shortest", "-y", out_mp4])
    print("MP4_OK", out_mp4, os.path.getsize(out_mp4))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
