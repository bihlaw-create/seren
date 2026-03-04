# somatic_awareness_module.py
"""
身體覺察引導模組 v2.0（兩段式 + safety gating）
"""

import json
import re

SOMATIC_DETECT_PROMPT = """你是身體覺察專家。只回 JSON：
{
  "has_somatic_signal": true/false,
  "body_location": "胸口/喉嚨/肩膀/肚子/手腳冰冷/...",
  "intensity": 1-10,
  "pattern": "tight|numb|hot|cold|shaky|heavy",
  "recommended_mode": "micro_grounding|resource_install|ask_more|skip",
  "one_best_question": "一句最該問的身體覺察問題",
  "safety_ok": true/false
}
"""


def safe_json_parse(raw, default=None):
    if not raw:
        return default
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        pass
    cleaned = re.sub(r"```json\s*|```\s*", "", raw).strip()
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        pass
    m = re.search(r"\{[^{}]*(?:\{[^{}]*\}[^{}]*)*\}", cleaned, re.DOTALL)
    if m:
        try:
            return json.loads(m.group(0))
        except json.JSONDecodeError:
            pass
    return default


class SomaticAwarenessModule:
    def __init__(self):
        pass

    def detect(self, client, message: str, recent_context: str) -> dict:
        prompt = SOMATIC_DETECT_PROMPT + f"\n上下文：{recent_context[-800:]}\n當前訊息：{message}"
        try:
            resp = client.messages.create(
                model="claude-haiku-4-5-20251001",
                max_tokens=350,
                messages=[{"role": "user", "content": prompt}]
            )
            return safe_json_parse(resp.content[0].text.strip()) or {"has_somatic_signal": False}
        except Exception:
            return {"has_somatic_signal": False}

    def generate_guidance(self, client, message: str, detection: dict) -> str:
        if not detection.get("has_somatic_signal"):
            return ""
        # 只產生短、可嵌入的引導片段
        prompt = f"用極溫柔、一步一步的方式，引導用戶做以下身體覺察（最多 3 句話）：\n位置：{detection.get('body_location')}\n模式：{detection.get('pattern')}\n推薦模式：{detection.get('recommended_mode')}"
        try:
            resp = client.messages.create(
                model="claude-haiku-4-5-20251001",
                max_tokens=300,
                messages=[{"role": "user", "content": prompt}]
            )
            guidance = resp.content[0].text.strip()
            return f"\n\n<clinical_overlay type=\"somatic_guidance\">\n{guidance}\n</clinical_overlay>"
        except Exception:
            return ""
