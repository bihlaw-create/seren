#!/usr/bin/env python3
"""
Soul Weaver Web App
- FastAPI + WebSocket chat
- Reuses counseling pipeline (safety/emotion/router/RAG/memory)
- Bilingual UI support (zh/en) with response language steering
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from anthropic import Anthropic

from counseling_agent import (
    ENABLE_PROMPT_CACHING,
    MAX_HISTORY_MESSAGES,
    MAX_TOKENS_REPLY,
    MODEL_CONFIG,
    PROMPT_CACHING_BETA,
    SUMMARY_INTERVAL,
    _build_system_payload,
    build_router_injection,
    build_safety_injection,
    generate_summary,
    get_recent_context,
    load_system_prompt,
    parallel_analyze,
    MemoryManager,
    MemoryRetriever,
    KnowledgeRetriever,
    TurnLogger,
)
from somatic_awareness_module import SomaticAwarenessModule
from transference_module import TransferenceModule


WEB_DIR = Path("web")
APP_TITLE = "Soul Weaver Web"


class CreateSessionBody(BaseModel):
    user_id: Optional[str] = None
    language: Optional[str] = "zh"
    symbol_choice: Optional[str] = None


@dataclass
class SessionState:
    session_id: str
    user_id: str
    language: str
    symbol_choice: str
    memory: MemoryManager
    turn_logger: TurnLogger
    history: list[dict[str, str]]
    turn: int = 0
    session_risk: str = "low"
    last_school: str = ""
    memory_retriever: Optional[MemoryRetriever] = None
    somatic_module: SomaticAwarenessModule = field(default_factory=SomaticAwarenessModule)
    transference_module: TransferenceModule = field(default_factory=TransferenceModule)
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)


app = FastAPI(title=APP_TITLE)
if WEB_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(WEB_DIR)), name="static")

API_KEY = os.getenv("ANTHROPIC_API_KEY")
anthropic_client = Anthropic(api_key=API_KEY) if API_KEY else None
base_prompt = load_system_prompt()
sessions: dict[str, SessionState] = {}
_knowledge_retriever: Optional[KnowledgeRetriever] = None


def _safe_user_id(value: Optional[str]) -> str:
    raw = (value or "").strip()
    if not raw:
        return f"guest_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
    clean = re.sub(r"[^a-zA-Z0-9_-]+", "_", raw)
    return clean[:48] or "guest"


def _norm_lang(value: Optional[str]) -> str:
    v = (value or "zh").strip().lower()
    if v in ("zh", "zh-tw", "zh-hant"):
        return "zh"
    if v in ("en", "en-us", "en-gb"):
        return "en"
    return "zh"


def _language_overlay(language: str) -> str:
    if language == "en":
        return (
            '\n\n<language_rule>'
            "Respond in natural English by default. "
            "If user writes in Chinese, you may mirror Chinese."
            "</language_rule>"
        )
    return (
        '\n\n<language_rule>'
        "預設使用自然繁體中文回覆。"
        "若用戶明確以英文對話，可鏡像英文。"
        "</language_rule>"
    )


def _compress_history(history: list[dict[str, str]], working_memory: list[dict[str, str]]) -> list[dict[str, str]]:
    if len(history) <= MAX_HISTORY_MESSAGES:
        return history
    head = history[:2]
    tail = history[-(MAX_HISTORY_MESSAGES - 4):]
    note = "[系統：中段已壓縮。"
    if working_memory:
        wm = working_memory[-1]
        if wm.get("topic"):
            note += f" 先前：{wm['topic']}。"
        if wm.get("core_belief"):
            note += f" 信念：{wm['core_belief']}。"
    note += "]"
    return head + [{"role": "user", "content": note}, {"role": "assistant", "content": "好的，延續脈絡。"}] + tail


def _call_model(client: Anthropic, base: str, dynamic: str, messages: list[dict[str, str]]) -> str:
    system_payload = _build_system_payload(base, dynamic, ENABLE_PROMPT_CACHING)
    headers = (
        {"anthropic-beta": PROMPT_CACHING_BETA}
        if ENABLE_PROMPT_CACHING and base
        else None
    )
    try:
        resp = client.messages.create(
            model=MODEL_CONFIG["primary"],
            max_tokens=MAX_TOKENS_REPLY,
            system=system_payload,
            messages=messages,
            extra_headers=headers,
        )
        return resp.content[0].text
    except Exception:
        fallback = _build_system_payload(base, dynamic, enable_prompt_cache=False)
        resp = client.messages.create(
            model=MODEL_CONFIG["primary"],
            max_tokens=MAX_TOKENS_REPLY,
            system=fallback,
            messages=messages,
        )
        return resp.content[0].text


def _command_reply(state: SessionState, text: str) -> Optional[str]:
    if text == "/reset":
        state.history = [{"role": "assistant", "content": OPENING_MSG[state.language]}]
        state.turn = 0
        state.session_risk = "low"
        state.last_school = ""
        return "Session reset."
    if text == "/case":
        d = state.memory.case.data
        if not d.get("presenting_problem"):
            return "No case formulation yet."
        return (
            f"Problem: {d.get('presenting_problem','')}\n"
            f"Narrative: {d.get('formulation_narrative','')}"
        )
    if text == "/homework":
        return state.memory.case.get_homework_status()
    if text == "/history":
        if not state.memory.sessions:
            return "No history yet."
        lines = [f"{i+1}. {s.get('timestamp','')[:10]} {s.get('main_topic','')}" for i, s in enumerate(state.memory.sessions[-10:])]
        return "\n".join(lines)
    if text == "/summary":
        if len(state.history) < 4:
            return "Not enough turns for summary."
        s = generate_summary(anthropic_client, state.history)  # type: ignore[arg-type]
        if not s:
            return "Summary unavailable."
        return (
            f"Topic: {s.get('main_topic','?')}\n"
            f"Belief: {s.get('core_belief','?')}\n"
            f"Insight: {s.get('key_insight','?')}"
        )
    return None


def _process_user_message(state: SessionState, user_input: str) -> dict[str, Any]:
    command_out = _command_reply(state, user_input)
    if command_out is not None:
        state.history.append({"role": "user", "content": user_input})
        state.history.append({"role": "assistant", "content": command_out})
        state.memory.save()
        return {"reply": command_out, "meta": {"command": True}}

    state.turn += 1
    ctx = get_recent_context(state.history, n=8)
    wm_text = state.memory.get_working_memory_text()

    analysis = parallel_analyze(
        anthropic_client, user_input, ctx, state.session_risk, state.turn, wm_text, state.last_school  # type: ignore[arg-type]
    )
    safety = analysis["safety"] or {"level": "medium", "source": "null"}
    emotion = analysis["emotion"]
    routing = analysis["routing"]

    somatic_detection = state.somatic_module.detect(anthropic_client, user_input, ctx)  # type: ignore[arg-type]
    trans_detection = state.transference_module.detect_transference(anthropic_client, user_input, ctx)  # type: ignore[arg-type]
    counter_detection = state.transference_module.detect_countertransference(anthropic_client, user_input, ctx)  # type: ignore[arg-type]

    if trans_detection.get("rupture_flag") in ("mild", "severe") or trans_detection.get("has_transference"):
        routing = routing or {}
        routing["clinical_task"] = "intervention"
        routing["target"] = "interpersonal"
        routing["depth"] = "exploratory"
        routing["suggested_technique"] = "relationship_repair"

    if safety.get("level") == "high":
        state.session_risk = "high"
        state.memory.profile["risk_history"].append({"date": datetime.now().isoformat(), "level": "high"})
        state.memory.save()

    if emotion:
        state.memory.add_emotion(emotion)
    if routing:
        state.last_school = routing.get("primary_school", "")

    chunks_used: list[dict[str, Any]] = []
    knowledge_text = ""
    memory_rag_text = ""

    if _knowledge_retriever and routing:
        try:
            knowledge_text, chunks_used = _knowledge_retriever.retrieve(routing, fallback_query=user_input)
        except Exception:
            pass
    if state.memory_retriever:
        try:
            memory_rag_text = state.memory_retriever.retrieve(user_input)
        except Exception:
            pass

    state.history.append({"role": "user", "content": user_input})
    fresh = state.memory.get_context_for_prompt(memory_rag_text)
    dynamic_prompt = ""
    if fresh:
        dynamic_prompt += fresh
    if knowledge_text:
        dynamic_prompt += knowledge_text
    dynamic_prompt += build_safety_injection(safety, state.session_risk)
    dynamic_prompt += build_router_injection(routing)
    dynamic_prompt += _language_overlay(state.language)

    somatic_guidance = state.somatic_module.generate_guidance(anthropic_client, user_input, somatic_detection)  # type: ignore[arg-type]
    repair_guidance = state.transference_module.generate_repair_guidance(
        anthropic_client, user_input, trans_detection, counter_detection  # type: ignore[arg-type]
    )
    counter_reflect = state.transference_module.reflect_countertransference(
        anthropic_client, user_input, counter_detection  # type: ignore[arg-type]
    )
    dynamic_prompt += somatic_guidance + repair_guidance + counter_reflect

    pending_repair_hw = None
    if (
        somatic_detection.get("has_somatic_signal")
        or trans_detection.get("has_transference")
        or counter_detection.get("has_countertransference")
    ):
        pending_repair_hw = state.transference_module.create_repair_homework()

    msgs = _compress_history(state.history, state.memory.working_memory)
    reply = _call_model(anthropic_client, base_prompt, dynamic_prompt, msgs)  # type: ignore[arg-type]
    state.history.append({"role": "assistant", "content": reply})

    if pending_repair_hw:
        existing = state.memory.case.data.get("homework", [])
        new_hash = pending_repair_hw.get("homework_hash", "")
        new_week = pending_repair_hw.get("week_key", "")
        dup = False
        for h in existing:
            if new_hash and h.get("homework_hash") == new_hash:
                dup = True
                break
            if h.get("technique") == pending_repair_hw.get("technique") and h.get("week_key") == new_week:
                dup = True
                break
        if not dup:
            state.memory.case.data.setdefault("homework", []).append(pending_repair_hw)
            state.memory.case.save()

    if trans_detection.get("has_transference"):
        state.memory.case.update_case_formulation_with_transference(trans_detection)
    state.memory.case.record_countertransference(counter_detection)

    state.turn_logger.log(state.turn, user_input, safety, emotion, routing, chunks_used, reply)

    if state.turn > 0 and state.turn % SUMMARY_INTERVAL == 0:
        s = generate_summary(anthropic_client, state.history)  # type: ignore[arg-type]
        if s:
            state.memory.add_session_summary(s)
            if state.memory_retriever:
                try:
                    state.memory_retriever.store_summary(s)
                except Exception:
                    pass
        state.memory.case.update_from_llm(anthropic_client, state.history)  # type: ignore[arg-type]

    state.memory.save()
    return {
        "reply": reply,
        "meta": {
            "turn": state.turn,
            "risk": safety.get("level", "unknown"),
            "emotion": (emotion or {}).get("primary_emotion", ""),
            "school": (routing or {}).get("primary_school", ""),
        },
    }


OPENING_MSG = {
    "zh": "嗨，歡迎你來到這裡。你可以慢慢說，我會陪你把感受梳理清楚。",
    "en": "Hi, welcome. Take your time and share what's on your mind. I'm here with you.",
}


@app.on_event("startup")
def _startup() -> None:
    global _knowledge_retriever
    if not API_KEY:
        print("⚠ ANTHROPIC_API_KEY not set. Web chat will fail until key is configured.")
    try:
        _knowledge_retriever = KnowledgeRetriever()
        print("📚 Web: Knowledge RAG connected.")
    except Exception:
        _knowledge_retriever = None
        print("ℹ Web: Knowledge RAG unavailable.")


@app.get("/")
def root() -> FileResponse:
    index = WEB_DIR / "index.html"
    if not index.exists():
        raise HTTPException(status_code=404, detail="web/index.html not found")
    return FileResponse(index)


@app.get("/api/health")
def health() -> JSONResponse:
    return JSONResponse(
        {
            "ok": True,
            "anthropic_key": bool(API_KEY),
            "knowledge_rag": _knowledge_retriever is not None,
            "sessions": len(sessions),
        }
    )


@app.post("/api/session")
def create_session(body: CreateSessionBody) -> JSONResponse:
    if anthropic_client is None:
        raise HTTPException(status_code=500, detail="ANTHROPIC_API_KEY not configured")

    user_id = _safe_user_id(body.user_id)
    language = _norm_lang(body.language)
    symbol_choice = (body.symbol_choice or "poly").strip()[:24]
    session_id = uuid.uuid4().hex

    memory = MemoryManager(user_id)
    if not memory.profile.get("consent_given"):
        memory.profile["consent_given"] = True
        memory.profile["consent_date"] = datetime.now().isoformat()
        memory.save()

    m_retriever = None
    try:
        m_retriever = MemoryRetriever(user_id=user_id)
    except Exception:
        m_retriever = None

    state = SessionState(
        session_id=session_id,
        user_id=user_id,
        language=language,
        symbol_choice=symbol_choice,
        memory=memory,
        turn_logger=TurnLogger(user_id),
        history=[{"role": "assistant", "content": OPENING_MSG[language]}],
        memory_retriever=m_retriever,
    )
    sessions[session_id] = state
    return JSONResponse(
        {
            "session_id": session_id,
            "user_id": user_id,
            "language": language,
            "opening": OPENING_MSG[language],
        }
    )


@app.websocket("/ws/{session_id}")
async def ws_chat(websocket: WebSocket, session_id: str) -> None:
    await websocket.accept()
    state = sessions.get(session_id)
    if not state:
        await websocket.send_json({"type": "error", "message": "invalid session_id"})
        await websocket.close()
        return

    await websocket.send_json({"type": "ready", "opening": state.history[0]["content"]})
    try:
        while True:
            raw = await websocket.receive_text()
            try:
                payload = json.loads(raw)
            except json.JSONDecodeError:
                await websocket.send_json({"type": "error", "message": "invalid json"})
                continue

            kind = payload.get("type", "")
            if kind == "ping":
                await websocket.send_json({"type": "pong"})
                continue
            if kind != "user_message":
                await websocket.send_json({"type": "error", "message": "unknown message type"})
                continue

            text = str(payload.get("text", "")).strip()
            if not text:
                await websocket.send_json({"type": "error", "message": "empty text"})
                continue

            lang = payload.get("language")
            if lang:
                state.language = _norm_lang(lang)

            await websocket.send_json({"type": "thinking"})
            async with state.lock:
                try:
                    result = await asyncio.to_thread(_process_user_message, state, text)
                except Exception as exc:
                    await websocket.send_json({"type": "error", "message": f"server error: {exc}"})
                    continue
            await websocket.send_json({"type": "assistant", "text": result["reply"], "meta": result["meta"]})
    except WebSocketDisconnect:
        return
