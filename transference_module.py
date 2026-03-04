# transference_module.py
"""
移情 + 反移情 + Alliance/Rupture 修復模組 v3.0
已融入 gating 規則與臨床安全門檻
"""

import json
import re
from datetime import datetime
from hashlib import md5

# ====================== 移情 + Alliance/Rupture 偵測 ======================
ALLIANCE_RUPTURE_PROMPT = """你是聯盟破裂偵測專家。只回 JSON：
{
  "alliance_score": 1-10,
  "rupture_flag": "none|mild|severe",
  "rupture_type": "attack|withdraw|test|shame|hopeless|idealizing",
  "transference_type": "positive/negative/idealizing/devaluing/resistant",
  "recommended_move": "validate+boundary|explore_meaning|offer_choice|repair_script|pause",
  "confidence": 0-1
}
"""

# ====================== 反移情偵測 ======================
COUNTERTRANSFERENCE_PROMPT = """你是反移情覺察專家。只回 JSON：
{
  "has_countertransference": true/false,
  "counter_type": "warmth/protective/frustration/boredom/helplessness/over-identification",
  "intensity": 1-10,
  "internal_feeling": "AI 此刻內在的真實感覺（一句話）",
  "suggested_use": "如何把這個感覺轉化為療癒對話"
}
只在 AI 對用戶產生強烈情緒反應時才 true。
"""

# ====================== 反移情反映 ======================
COUNTERTRANSFERENCE_REFLECT_PROMPT = """溫和反映反移情（僅在 alliance_score ≥ 6 時使用）。
用極溫柔、好奇的語氣說出你對用戶的感覺。
範例：「當你剛才這樣說的時候，我心裡有一種很想保護你的感覺…這讓你有什麼感覺嗎？」
"""


RELATIONSHIP_REPAIR_HOMEWORK = {
    "technique": "關係修復練習",
    "description": "下次對話時，請試著告訴我你對我的感覺（例如『我覺得你有點像我以前的老師』），然後我們一起溫柔探索這個感覺。",
    "frequency": "下次對話時",
    "success_criteria": "至少說出一句對我的感覺",
    "next_check_question": "上次你有試著說出對我的感覺嗎？說出來後感覺如何？",
}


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


class TransferenceModule:
    def __init__(self):
        self.last_alliance_score = 7  # 預設中等聯盟

    def detect_alliance_and_transference(self, client, message: str, recent_context: str) -> dict:
        prompt = ALLIANCE_RUPTURE_PROMPT + f"\n上下文：{(recent_context or '')[-1000:]}\n當前訊息：{message}"
        try:
            resp = client.messages.create(
                model="claude-haiku-4-5-20251001",
                max_tokens=400,
                messages=[{"role": "user", "content": prompt}],
            )
            result = safe_json_parse(resp.content[0].text.strip())
            if result:
                score = result.get("alliance_score", 7)
                if isinstance(score, (int, float)):
                    self.last_alliance_score = max(1, min(int(score), 10))
                return result
        except Exception:
            pass
        return {
            "alliance_score": 5,
            "rupture_flag": "none",
            "rupture_type": "test",
            "transference_type": None,
            "recommended_move": "explore_meaning",
            "confidence": 0.3,
        }

    # Backward-compatible name used by counseling_agent.py
    def detect_transference(self, client, message: str, recent_context: str) -> dict:
        result = self.detect_alliance_and_transference(client, message, recent_context)
        t_type = result.get("transference_type")
        has_transference = t_type in {
            "positive",
            "negative",
            "idealizing",
            "devaluing",
            "resistant",
        }
        result["has_transference"] = has_transference
        return result

    def detect_countertransference(self, client, message: str, recent_context: str) -> dict:
        prompt = COUNTERTRANSFERENCE_PROMPT + f"\n上下文：{(recent_context or '')[-1000:]}\n當前訊息：{message}"
        try:
            resp = client.messages.create(
                model="claude-haiku-4-5-20251001",
                max_tokens=300,
                messages=[{"role": "user", "content": prompt}],
            )
            result = safe_json_parse(resp.content[0].text.strip())
            if result:
                return result
        except Exception:
            pass
        return {
            "has_countertransference": False,
            "counter_type": "warmth",
            "intensity": 3,
            "internal_feeling": "",
            "suggested_use": "",
        }

    def generate_repair_guidance(self, client, message: str, trans: dict, counter: dict) -> str:
        """輸出 clinical overlay，僅作內部臨床控制，不直接外顯技術詞。"""
        has_trans = bool(trans.get("has_transference"))
        has_counter = bool(counter.get("has_countertransference"))
        if not (has_trans or has_counter):
            return ""

        alliance = trans.get("alliance_score", self.last_alliance_score)
        rupture = trans.get("rupture_flag", "none")
        move = trans.get("recommended_move", "explore_meaning")
        lines = [
            '<clinical_overlay type="relationship_repair" hidden="true">',
            "硬規則：不可直說移情/反移情術語，不可像教科書分析，不可防衛。",
            f"聯盟分數：{alliance} | 破裂程度：{rupture} | 建議動作：{move}",
            "回應骨架：先接情緒→短句反映期待→給一個可選擇的探索邀請→回到合作當下。",
        ]
        if has_trans:
            lines.append(
                f"移情線索：{trans.get('transference_type')} / 置信 {trans.get('confidence', 0)}"
            )
        if has_counter:
            lines.append(
                f"反移情線索：{counter.get('counter_type')} ({counter.get('intensity', 0)}/10)，用法：{counter.get('suggested_use', '')}"
            )
        lines.append("</clinical_overlay>")
        return "\n" + "\n".join(lines)

    def reflect_countertransference(self, client, message: str, counter: dict) -> str:
        """只有聯盟分數夠高才反映反移情"""
        if not counter.get("has_countertransference") or self.last_alliance_score < 6:
            return ""
        prompt = COUNTERTRANSFERENCE_REFLECT_PROMPT + f"\nAI內在感覺：{counter.get('internal_feeling','')}"
        try:
            resp = client.messages.create(
                model="claude-haiku-4-5-20251001",
                max_tokens=350,
                messages=[{"role": "user", "content": prompt}],
            )
            text = resp.content[0].text.strip()
            return (
                "\n\n<clinical_overlay type=\"countertransference_reflect\" hidden=\"true\">\n"
                f"{text}\n"
                "</clinical_overlay>"
            )
        except Exception:
            return ""

    def create_repair_homework(self):
        now = datetime.now()
        iso_week = now.isocalendar()
        week_key = f"{iso_week.year}-W{iso_week.week:02d}"
        hw = dict(RELATIONSHIP_REPAIR_HOMEWORK)
        hw["id"] = f"repair_{now.strftime('%Y%m%d_%H%M%S')}"
        hw["status"] = "assigned"
        hw["assigned_date"] = now.isoformat()
        hw["week_key"] = week_key
        hw["homework_hash"] = md5(f"{hw['technique']}|{hw['description']}|{week_key}".encode("utf-8")).hexdigest()[:12]
        return hw
