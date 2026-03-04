#!/usr/bin/env python3
"""
心靈嚮導 v4.8 Beta — MVP-Ready 臨床級心理分析 Agent（最終整合版）
包含：
- 身體覺察引導模組（Somatic Awareness）
- 移情 + 反移情反映模組（含 Alliance/Rupture gating）
- 雙軌 RAG + Streaming + 督導回放 + 作業去重

使用：
  pip install anthropic
  pip install chromadb sentence-transformers  # 可選：啟用 RAG
  export ANTHROPIC_API_KEY="sk-ant-..."
  python rag_chunker.py          # 首次：生成知識卡片
  python counseling_agent.py
"""

import os, sys, json, re
from datetime import datetime
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed
from data_contract import (
    normalize_routing_payload,
    normalize_school_id,
    normalize_router_school_for_log,
)
from transference_module import TransferenceModule
from somatic_awareness_module import SomaticAwarenessModule

try:
    from anthropic import Anthropic
except ImportError:
    print("pip install anthropic"); sys.exit(1)

# Chroma 可選依賴
try:
    import chromadb
    from chromadb.utils import embedding_functions
    CHROMA_AVAILABLE = True
except ImportError:
    CHROMA_AVAILABLE = False


# ╔══════════════════════════════════════════════════════════════╗
# ║  配置區                                                      ║
# ╚══════════════════════════════════════════════════════════════╝

MODEL_CONFIG = {
    "primary":  "claude-opus-4-6",
    "fast":     "claude-haiku-4-5-20251001",
    "advanced": "claude-opus-4-6",
}

MAX_TOKENS_REPLY       = 1024
MAX_TOKENS_ANALYSIS    = 350
MAX_TOKENS_SUMMARY     = 1024
MAX_TOKENS_FORMULATION = 1200
ENABLE_PROMPT_CACHING  = True
PROMPT_CACHING_BETA    = "prompt-caching-2024-07-31"

CORE_PROMPT_FILE = "core_system_prompt.txt"
MEMORY_DIR = Path("memory")
MEMORY_DIR.mkdir(exist_ok=True)

CHROMA_DB_PATH = "./chroma_db"
CHROMA_KNOWLEDGE = "counseling_knowledge"
EMBEDDING_MODEL = "paraphrase-multilingual-MiniLM-L12-v2"

SUMMARY_INTERVAL     = 10
MAX_HISTORY_MESSAGES = 40

TURN_LOG_DIR = Path("turn_logs")
TURN_LOG_DIR.mkdir(exist_ok=True)


# ╔══════════════════════════════════════════════════════════════╗
# ║  0. 工具函數                                                  ║
# ╚══════════════════════════════════════════════════════════════╝

def safe_json_parse(raw, default=None):
    if not raw: return default
    try: return json.loads(raw)
    except json.JSONDecodeError: pass
    cleaned = re.sub(r"```json\s*|```\s*", "", raw).strip()
    try: return json.loads(cleaned)
    except json.JSONDecodeError: pass
    m = re.search(r"\{[^{}]*(?:\{[^{}]*\}[^{}]*)*\}", cleaned, re.DOTALL)
    if m:
        try: return json.loads(m.group(0))
        except json.JSONDecodeError: pass
    return default


# ╔══════════════════════════════════════════════════════════════╗
# ║  1. 安全護欄                                                  ║
# ╚══════════════════════════════════════════════════════════════╝

HIGH_RISK_KEYWORDS = [
    "想死","不想活","自殺","結束自己","結束生命","去死","活不下去",
    "了結","跳下去","割腕","吞藥","上吊","燒炭","想殺","殺了",
    "傷害自己","自殘","自我傷害","沒有活著的意義",
    "這個世界沒有我會更好","大家沒有我比較好",
    "suicide","kill myself","end my life","self-harm","want to die","cut myself",
]
MEDIUM_RISK_KEYWORDS = [
    "恐慌發作","恐慌症","幻覺","幻聽","有聲音在跟我說",
    "解離","失去現實感","不知道自己是誰","靈魂出竅",
    "失控","崩潰","撐不住了","快瘋了","創傷","閃回",
    "flashback","panic attack","好幾天沒吃東西","好幾天沒睡",
]

CRISIS_RESOURCES = """🆘 緊急求助專線：
【台灣】 生命線 1925 ｜ 安心專線 1925（24hr）
【中國】 希望熱線 400-161-9995（24hr）
【香港】 撒瑪利亞 2389 2222 ｜ 生命熱線 2382 0000
請現在就撥打。"""

SAFETY_CLASSIFIER_PROMPT = """心理安全風險分類器。只回 JSON：
{{"risk_level":"high/medium/low","reasoning":"一句話"}}
high=自殺自傷傷人、告別、持續絕望  medium=嚴重困擾無自傷  low=一般
寧可高估。「不想繼續了」→high。上下文持續惡化→至少medium。
上下文：{context}
當前：{message}"""


def check_safety_keywords(text):
    tl = text.lower()
    r = {"level":"low","triggered":[],"source":"keyword"}
    for kw in HIGH_RISK_KEYWORDS:
        if kw in tl: r["level"]="high"; r["triggered"].append(kw)
    if r["level"]=="high": return r
    for kw in MEDIUM_RISK_KEYWORDS:
        if kw in tl: r["level"]="medium"; r["triggered"].append(kw)
    return r

def check_safety_llm(client, text, ctx=""):
    prompt = SAFETY_CLASSIFIER_PROMPT.format(context=ctx or "（首次）", message=text)
    try:
        resp = client.messages.create(model=MODEL_CONFIG["fast"],max_tokens=MAX_TOKENS_ANALYSIS,
            messages=[{"role":"user","content":prompt}])
        r = safe_json_parse(resp.content[0].text.strip())
        if r and "risk_level" in r: r["source"]="llm"; return r
    except Exception: pass
    return {"risk_level":"medium","source":"llm_fail_safe","reasoning":"分類器異常→medium"}

def check_safety(client, text, ctx="", session_risk="low"):
    kw = check_safety_keywords(text)
    if kw["level"]=="high": return {"level":"high","source":"keyword","details":kw["triggered"]}
    llm = check_safety_llm(client, text, ctx)
    order = {"low":0,"medium":1,"high":2}
    final = max(kw["level"], llm.get("risk_level","medium"), key=lambda x: order.get(x,0))
    if session_risk=="high" and final=="low": final="medium"
    return {"level":final,"source":"combined","llm_result":llm}


# ╔══════════════════════════════════════════════════════════════╗
# ║  2. 情緒分析                                                  ║
# ╚══════════════════════════════════════════════════════════════╝

EMOTION_PROMPT = """情緒分析。只回 JSON：
{{"primary_emotion":"joy/sadness/anger/fear/shame/guilt/hope/love/loneliness/anxiety/numbness/confusion",
"intensity":1-10,"secondary_emotion":"","emotional_need":"被理解/被接納/安全感/方向感/連結/獨處"}}
文字：{text}"""

def analyze_emotion(client, text):
    try:
        resp = client.messages.create(model=MODEL_CONFIG["fast"],max_tokens=MAX_TOKENS_ANALYSIS,
            messages=[{"role":"user","content":EMOTION_PROMPT.format(text=text)}])
        return safe_json_parse(resp.content[0].text.strip())
    except Exception: return None


# ╔══════════════════════════════════════════════════════════════╗
# ║  3. Router（+ search_query）                                  ║
# ╚══════════════════════════════════════════════════════════════╝

ROUTER_PROMPT = """臨床心理路由器。只回 JSON：
{{
  "primary_school":"學派","secondary_school":"","routing_reason":"一句話",
  "suggested_technique":"技術","phase":"listening/exploring/action/closing",
  "clinical_task":"assessment/formulation/intervention/relapse_prevention",
  "target":"cognition/emotion/interpersonal/behavior/meaning",
  "depth":"supportive/exploratory/interpretive",
  "search_query":"給知識庫的精準中文檢索語句（5-20字）"
}}
★ search_query 範例：
  「大家覺得我是白痴」→ "CBT認知扭曲-讀心術與災難化"
  「我什麼都做不好」→ "以偏概全認知重構"
  「跟媽媽吵架」→ "家庭溝通Satir冰山"

學派（只能用以下 canonical id）：rogers,cbt,dbt,act,existential,psychodynamic,family_systems,
rebt,behavioral,adlerian,horney,erikson,maslow,emdr_referral,kahneman

前3輪→assessment,supportive / 有覺察→formulation,exploratory
準備改變→intervention / 作業回報→relapse_prevention

用戶：{message}  情緒：{emotion}  輪次：{turn_count}
工作記憶：{working_memory}  上輪學派：{last_school}"""

def route_agent(client, message, emotion, turn_count, working_memory="", last_school=""):
    emo_str = json.dumps(emotion, ensure_ascii=False) if emotion else "無"
    prompt = ROUTER_PROMPT.format(message=message,emotion=emo_str,turn_count=turn_count,
        working_memory=working_memory or "無",last_school=last_school or "無")
    try:
        resp = client.messages.create(model=MODEL_CONFIG["fast"],max_tokens=MAX_TOKENS_ANALYSIS,
            messages=[{"role":"user","content":prompt}])
        parsed = safe_json_parse(resp.content[0].text.strip())
        return normalize_routing_payload(parsed)
    except Exception: return None


# ╔══════════════════════════════════════════════════════════════╗
# ║  4. 量表                                                      ║
# ╚══════════════════════════════════════════════════════════════╝

SCALES = {
    "phq9": {"name":"PHQ-9 憂鬱篩檢","max_per_item":3,
        "instruction":"過去兩週頻率？ 0=沒有 1=幾天 2=超過一半 3=幾乎每天",
        "items":["1.提不起勁","2.心情低落","3.睡眠問題","4.疲倦","5.食慾問題",
                 "6.覺得自己很糟","7.難集中","8.動作異常","9.有傷害自己的念頭"],
        "scoring":{(0,4):"✅輕微",(5,9):"🟡輕度",(10,14):"🟠中度-建議諮商",
                   (15,19):"🔴中重度-建議就醫",(20,27):"🔴重度-盡快就醫"}},
    "gad7": {"name":"GAD-7 焦慮量表","max_per_item":3,
        "instruction":"過去兩週頻率？ 0=沒有 1=幾天 2=超過一半 3=幾乎每天",
        "items":["1.緊張焦慮","2.不能停止擔憂","3.過度擔憂","4.難放鬆",
                 "5.無法靜坐","6.易惱怒","7.害怕"],
        "scoring":{(0,4):"✅輕微",(5,9):"🟡輕度",(10,14):"🟠中度",(15,21):"🔴重度"}},
    "who5": {"name":"WHO-5 身心健康","max_per_item":5,
        "instruction":"過去兩週？ 0=沒有 1=偶爾 2=少於一半 3=超過一半 4=大部分 5=所有",
        "items":["1.快樂","2.平靜","3.有活力","4.精神飽滿","5.有興趣"],
        "scoring":{(0,12):"🔴偏低",(13,16):"🟠中等偏低",(17,20):"🟡尚可",(21,25):"✅良好"}},
}

def run_scale(scale_key):
    if scale_key not in SCALES: print("  ⚠ 可用：phq9,gad7,who5"); return None
    sc = SCALES[scale_key]
    print(f"\n{'─'*50}\n📋 {sc['name']}\n{'─'*50}\n{sc['instruction']}\n")
    scores = []
    for item in sc["items"]:
        while True:
            try:
                s = int(input(f"  {item}\n  分數：").strip())
                if 0 <= s <= sc["max_per_item"]: scores.append(s); break
                print(f"  請輸入 0-{sc['max_per_item']}")
            except ValueError: print("  請輸入數字")
            except (EOFError,KeyboardInterrupt): print("\n  已取消"); return None
    total = sum(scores)
    mx = len(sc["items"]) * sc["max_per_item"]
    interp = next((t for (lo,hi),t in sc["scoring"].items() if lo<=total<=hi), "未知")
    r = {"scale":scale_key,"name":sc["name"],"total_score":total,"max_score":mx,
         "interpretation":interp,"item_scores":scores,"date":datetime.now().isoformat()}
    print(f"\n{'─'*50}\n  總分：{total}/{mx}\n  結果：{interp}\n{'─'*50}\n")
    if scale_key=="phq9" and len(scores)>=9 and scores[8]>=1:
        print("  ⚠️ 第9題提到傷害自己。\n"+CRISIS_RESOURCES)
    return r


# ╔══════════════════════════════════════════════════════════════╗
# ║  5. Case Formulation                                          ║
# ╚══════════════════════════════════════════════════════════════╝

EMPTY_CF = {"presenting_problem":"","triggers":[],"maintaining_factors":[],
    "protective_factors":[],"core_beliefs":[],"coping_stances":[],
    "treatment_goals":[],"treatment_plan":[],"homework":[],"next_check":"",
    "risk_level":"low","sessions_count":0,"last_updated":"","formulation_narrative":""}

CF_UPDATE_PROMPT = """資深臨床督導。更新個案概念化。只回 JSON。
規則：只改有新資訊的欄位。陣列只增不刪。homework新增/更新status。
當前：{current_cf}
對話：{conversation}
JSON格式：
{{"presenting_problem":"主訴","triggers":["誘發"],"maintaining_factors":["維持"],
"protective_factors":["保護"],"core_beliefs":["信念"],"coping_stances":["姿態"],
"treatment_goals":["目標"],"treatment_plan":["計畫"],
"homework":[{{"id":"hw_001","assigned_date":"","technique":"","description":"",
"frequency":"","success_criteria":"","next_check_question":"","status":"assigned","follow_up_notes":""}}],
"next_check":"","risk_level":"low/medium/high","formulation_narrative":"2-3句敘事"}}"""

class CaseFormulation:
    def __init__(self, user_dir):
        self.path = user_dir / "case_formulation.json"
        self.data = self._load()
    def _load(self):
        if self.path.exists():
            with open(self.path,"r",encoding="utf-8") as f: return {**EMPTY_CF,**json.load(f)}
        return {**EMPTY_CF}
    def save(self):
        self.data["last_updated"] = datetime.now().isoformat()
        with open(self.path,"w",encoding="utf-8") as f: json.dump(self.data,f,ensure_ascii=False,indent=2)
    def update_from_llm(self, client, conv):
        recent = conv[-20:]
        ct = "\n".join(f"{'用戶' if m['role']=='user' else '嚮導'}：{m['content']}" for m in recent)
        prompt = CF_UPDATE_PROMPT.format(current_cf=json.dumps(self.data,ensure_ascii=False,indent=2),conversation=ct)
        try:
            resp = client.messages.create(model=MODEL_CONFIG["fast"],max_tokens=MAX_TOKENS_FORMULATION,
                messages=[{"role":"user","content":prompt}])
            upd = safe_json_parse(resp.content[0].text.strip())
            if upd:
                old_hw = {h.get("id"):h for h in self.data.get("homework",[]) if h.get("id")}
                for h in upd.get("homework",[]):
                    hid = h.get("id","")
                    if hid and hid in old_hw: old_hw[hid].update(h)
                    elif hid: old_hw[hid] = h
                upd["homework"] = list(old_hw.values())
                upd["sessions_count"] = self.data.get("sessions_count",0)+1
                self.data = upd; self.save(); return True
        except Exception as e: print(f"  ⚠ CF：{e}")
        return False
    def get_for_prompt(self):
        d = self.data
        if not d.get("presenting_problem"): return ""
        p = ['<case_formulation type="state_machine">']
        if d["presenting_problem"]: p.append(f'  <problem>{d["presenting_problem"]}</problem>')
        if d["core_beliefs"]: p.append(f'  <beliefs>{" | ".join(d["core_beliefs"][-3:])}</beliefs>')
        if d["triggers"]: p.append(f'  <triggers>{", ".join(d["triggers"][-5:])}</triggers>')
        if d["maintaining_factors"]: p.append(f'  <maintaining>{", ".join(d["maintaining_factors"][-3:])}</maintaining>')
        if d["protective_factors"]: p.append(f'  <protective>{", ".join(d["protective_factors"][-3:])}</protective>')
        if d["treatment_goals"]: p.append(f'  <goals>{"; ".join(d["treatment_goals"][-3:])}</goals>')
        active = [h for h in d.get("homework",[]) if h.get("status") in ("assigned","in_progress")]
        if active:
            p.append('  <active_homework>')
            for h in active[-3:]:
                p.append(f'    <hw technique="{h.get("technique","")}" check="{h.get("next_check_question","")}">{h.get("description","")}</hw>')
            p.append('  </active_homework>')
            p.append('  <hw_rule>回訪時自然地用追問句問作業，像關心朋友。</hw_rule>')
        if d["next_check"]: p.append(f'  <next>{d["next_check"]}</next>')
        if d["formulation_narrative"]: p.append(f'  <narrative>{d["formulation_narrative"]}</narrative>')
        p.append('</case_formulation>'); return "\n".join(p)
    def get_homework_status(self):
        hw = self.data.get("homework",[])
        if not hw: return "  📭 尚無作業"
        icons = {"assigned":"📌","in_progress":"🔄","completed":"✅","skipped":"⏭️"}
        lines = ["  📋 作業追蹤："]
        for h in hw[-8:]:
            lines.append(f"    {icons.get(h.get('status'),'❓')} [{h.get('technique','')}] {h.get('description','')[:40]}")
        return "\n".join(lines)
    def update_case_formulation_with_transference(self, detection):
        """專門記錄移情模式"""
        if "transference_patterns" not in self.data:
            self.data["transference_patterns"] = []
        self.data["transference_patterns"].append({
            "date": datetime.now().isoformat(),
            "type": detection.get("transference_type", "unknown"),
            "trigger": detection.get("trigger_phrase", ""),
            "intensity": detection.get("intensity", 5)
        })
        self.data["transference_patterns"] = self.data["transference_patterns"][-8:]
        self.save()
    def record_countertransference(self, counter_detection):
        if not counter_detection.get("has_countertransference"):
            return
        if "countertransference_notes" not in self.data:
            self.data["countertransference_notes"] = []
        self.data["countertransference_notes"].append({
            "date": datetime.now().isoformat(),
            "type": counter_detection.get("counter_type"),
            "ai_feeling": counter_detection.get("internal_feeling"),
            "intensity": counter_detection.get("intensity")
        })
        self.data["countertransference_notes"] = self.data["countertransference_notes"][-6:]
        self.save()


# ╔══════════════════════════════════════════════════════════════╗
# ║  6. RAG 雙軌檢索                                              ║
# ╚══════════════════════════════════════════════════════════════╝

class KnowledgeRetriever:
    """軌道 A：大師知識庫。用 Router search_query + school 強制過濾檢索"""
    def __init__(self, db_path=CHROMA_DB_PATH):
        if not CHROMA_AVAILABLE: raise ImportError("chromadb")
        self.client = chromadb.PersistentClient(path=db_path)
        self.embed_fn = embedding_functions.SentenceTransformerEmbeddingFunction(model_name=EMBEDDING_MODEL)
        self.collection = self.client.get_collection(name=CHROMA_KNOWLEDGE,embedding_function=self.embed_fn)

    def retrieve(self, routing, fallback_query="", n_results=2):
        routing = normalize_routing_payload(routing)
        query = routing.get("search_query","") or fallback_query
        if not query: return "", []
        school = routing.get("primary_school","")
        results = None
        if school:
            try:
                # Contract v1: filter by canonical school_id.
                results = self.collection.query(
                    query_texts=[query], n_results=n_results, where={"school_id": school}
                )
            except Exception:
                results = None
        if results is None:
            results = self.collection.query(query_texts=[query],n_results=n_results)
        docs = results.get("documents",[[]])[0]
        metas = results.get("metadatas",[[]])[0]
        dists = results.get("distances",[[]])[0]
        if not docs: return "", []

        # Backward compatibility: legacy DB may not have school_id metadata.
        if school:
            packed = []
            for doc, meta, dist in zip(docs, metas, dists):
                meta_school = normalize_school_id((meta or {}).get("school_id") or (meta or {}).get("school"))
                if meta_school == school:
                    packed.append((doc, meta, dist))
            if packed:
                docs = [x[0] for x in packed]
                metas = [x[1] for x in packed]
                dists = [x[2] for x in packed]

        # ★ 督導耳語（Supervisor's Whisper）格式
        parts = [
            "\n\n═══════════════════════════════════════════",
            f"【📖 內部臨床督導指引】Router 建議學派：【{school}】",
            "───────────────────────────────────────────",
        ]
        chunks_meta = []
        for doc, meta, dist in zip(docs, metas, dists):
            conf = round(max(0,1-dist),2) if isinstance(dist,(int,float)) else 0.5
            did = meta.get("doc_id","?"); sec = meta.get("section",""); sub = meta.get("subtopic","")
            parts.append(f'<chunk doc_id="{did}" section="{sec}" subtopic="{sub}" confidence="{conf}">')
            parts.append(f'  {doc[:600]}')
            parts.append('</chunk>')
            chunks_meta.append({"doc_id":did,"section":sec,"subtopic":sub,"confidence":conf})

        parts.append("───────────────────────────────────────────")
        parts.append("⚠️ 這份指引僅供內部參考。")
        parts.append("嚴禁像教科書般唸出理論名稱（如「根據CBT模型」「這是災難化思維」）。")
        parts.append("請消化內化後，用極度自然、充滿同理心的白話口吻提出引導式問句。")
        parts.append("═══════════════════════════════════════════")
        return "\n".join(parts), chunks_meta


class MemoryRetriever:
    """軌道 B：個案記憶庫。語意檢索歷史摘要（取代硬塞最近 N 筆）"""
    def __init__(self, db_path=CHROMA_DB_PATH, user_id="default"):
        if not CHROMA_AVAILABLE: raise ImportError("chromadb")
        self.client = chromadb.PersistentClient(path=db_path)
        self.embed_fn = embedding_functions.SentenceTransformerEmbeddingFunction(model_name=EMBEDDING_MODEL)
        self.user_id = user_id
        self.collection = self.client.get_or_create_collection(
            name=f"memory_{user_id}", embedding_function=self.embed_fn)

    def store_summary(self, summary):
        doc_id = f"s_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
        text = json.dumps(summary, ensure_ascii=False)
        meta = {"user_id":self.user_id,"main_topic":summary.get("main_topic",""),
                "core_belief":summary.get("core_belief",""),"date":summary.get("timestamp","")}
        self.collection.upsert(ids=[doc_id], documents=[text], metadatas=[meta])

    def retrieve(self, query, n_results=3):
        try:
            results = self.collection.query(query_texts=[query], n_results=n_results)
            docs = results.get("documents",[[]])[0]
            if not docs: return ""
            parts = ['<retrieved_memory note="語意檢索歷史">']
            for doc in docs:
                parsed = safe_json_parse(doc)
                if parsed:
                    parts.append(f'  <hit topic="{parsed.get("main_topic","?")}" '
                                 f'belief="{parsed.get("core_belief","")}" '
                                 f'insight="{parsed.get("key_insight","")}"/>')
            parts.append('</retrieved_memory>'); return "\n".join(parts)
        except Exception: return ""


# ╔══════════════════════════════════════════════════════════════╗
# ║  7. 記憶管理                                                  ║
# ╚══════════════════════════════════════════════════════════════╝

class MemoryManager:
    def __init__(self, user_id="default"):
        self.user_id = user_id
        self.user_dir = MEMORY_DIR / user_id; self.user_dir.mkdir(exist_ok=True)
        self.profile_path = self.user_dir / "profile.json"
        self.sessions_path = self.user_dir / "sessions.json"
        self.emotions_path = self.user_dir / "emotions.json"
        self.scales_path = self.user_dir / "scales.json"
        self.profile = self._load(self.profile_path, {
            "created_at":datetime.now().isoformat(),"session_count":0,"key_themes":[],
            "emotional_trend":[],"important_insights":[],"core_beliefs_identified":[],
            "risk_history":[],"consent_given":False,"consent_date":""})
        self.sessions = self._load(self.sessions_path, [])
        self.emotions = self._load(self.emotions_path, [])
        self.scale_results = self._load(self.scales_path, [])
        self.working_memory = []
        self.case = CaseFormulation(self.user_dir)

    def _load(self, path, default):
        if path.exists():
            with open(path,"r",encoding="utf-8") as f: return json.load(f)
        return default
    def save(self):
        for p,d in [(self.profile_path,self.profile),(self.sessions_path,self.sessions),
                     (self.emotions_path,self.emotions),(self.scales_path,self.scale_results)]:
            with open(p,"w",encoding="utf-8") as f: json.dump(d,f,ensure_ascii=False,indent=2)

    def add_emotion(self, emo):
        emo["timestamp"] = datetime.now().isoformat()
        self.emotions.append(emo); self.emotions = self.emotions[-200:]
        self.profile["emotional_trend"].append({
            "date":emo["timestamp"],"emotion":emo.get("primary_emotion","?"),"intensity":emo.get("intensity",5)})
        self.profile["emotional_trend"] = self.profile["emotional_trend"][-50:]

    def add_scale_result(self, r): self.scale_results.append(r); self.save()

    def add_session_summary(self, s):
        s["timestamp"] = datetime.now().isoformat()
        self.sessions.append(s); self.profile["session_count"] += 1
        if s.get("core_belief"):
            b = self.profile["core_beliefs_identified"]
            if s["core_belief"] not in b: b.append(s["core_belief"]); self.profile["core_beliefs_identified"]=b[-10:]
        if s.get("key_insight"):
            self.profile["important_insights"].append(s["key_insight"])
            self.profile["important_insights"] = self.profile["important_insights"][-15:]
        self.working_memory.append({"topic":s.get("main_topic",""),"core_belief":s.get("core_belief",""),
            "insight":s.get("key_insight",""),"unfinished":s.get("unfinished","")})
        self.working_memory = self.working_memory[-5:]; self.save()

    def get_working_memory_text(self):
        if not self.working_memory: return ""
        parts = ['<working_memory>']
        for i,wm in enumerate(self.working_memory,1):
            items = " | ".join(f"{k}:{v}" for k,v in wm.items() if v)
            parts.append(f"  <note_{i}>{items}</note_{i}>")
        parts.append("</working_memory>"); return "\n".join(parts)

    def get_context_for_prompt(self, memory_rag_text=""):
        parts = []
        if self.sessions or self.emotions:
            parts.append("<long_term_memory>")
            parts.append(f"對話次數：{self.profile['session_count']}")
            if self.profile["core_beliefs_identified"]:
                parts.append(f"核心信念：{' | '.join(self.profile['core_beliefs_identified'][-3:])}")
            if self.profile["emotional_trend"]:
                recent = self.profile["emotional_trend"][-5:]
                parts.append("情緒：" + " → ".join(f"{e['emotion']}({e['intensity']})" for e in recent))
            if self.scale_results:
                lat = self.scale_results[-1]
                parts.append(f"量表：{lat['name']}={lat['total_score']}/{lat['max_score']}")
            if memory_rag_text:
                parts.append(memory_rag_text)
            else:
                for s in self.sessions[-3:]:
                    parts.append(f"  [{s.get('timestamp','?')[:10]}] {s.get('main_topic','?')}")
            parts.append("</long_term_memory>")
        cf = self.case.get_for_prompt()
        if cf: parts.append(""); parts.append(cf)
        if self.profile["core_beliefs_identified"]:
            parts.append("")
            parts.append("<continuity>自然連結過去核心信念，不相關則不強行連結。")
            parts.append(f"信念：{' | '.join(self.profile['core_beliefs_identified'][-3:])}</continuity>")
        wm = self.get_working_memory_text()
        if wm: parts.append(""); parts.append(wm)
        return "\n".join(parts) if parts else ""

    def get_emotion_timeline(self):
        if not self.emotions: return "  📭 尚無情緒紀錄"
        lines = ["  📊 情緒時間線（最近 15 筆）："]
        for e in self.emotions[-15:]:
            ts = e.get("timestamp","?")[11:16]; emo = e.get("primary_emotion","?")
            intensity = e.get("intensity",5)
            bar = "█"*min(intensity,10) if isinstance(intensity,int) else ""
            lines.append(f"    {ts} {emo:<12} {bar} ({intensity}/10)")
        return "\n".join(lines)


# ╔══════════════════════════════════════════════════════════════╗
# ║  8. 摘要 + 注入 + Log + 並行                                  ║
# ╚══════════════════════════════════════════════════════════════╝

SUMMARY_PROMPT = """督導摘要。只回 JSON：
{{"main_topic":"","emotion_score":5,"core_belief":"","coping_stance":"",
"schools_integration":"","key_insight":"","unfinished":"","risk_level":"low"}}
對話："""

def generate_summary(client, conv):
    recent = conv[-24:]
    text = "\n".join(f"{'用戶' if m['role']=='user' else '嚮導'}：{m['content']}" for m in recent)
    try:
        resp = client.messages.create(model=MODEL_CONFIG["fast"],max_tokens=MAX_TOKENS_SUMMARY,
            messages=[{"role":"user","content":SUMMARY_PROMPT+text}])
        return safe_json_parse(resp.content[0].text.strip())
    except Exception as e: print(f"  ⚠ 摘要：{e}"); return None

def build_safety_injection(safety, session_risk):
    if safety["level"]=="high":
        return ('\n\n<crisis_protocol priority="maximum">'
            "\n骨架：【1-接住情緒】→【2-安全確認：有想傷害自己嗎？】→【3-鼓勵找真人】→"
            f"【4-專線】{CRISIS_RESOURCES}"
            "\n禁止：只貼專線、說振作、保密、深度分析。</crisis_protocol>")
    elif safety["level"]=="medium":
        extra = "\n（本次曾觸發高風險，持續關注。）" if session_risk=="high" else ""
        return f'\n\n<safety_alert level="medium">先支持。適時建議就醫。{extra}</safety_alert>'
    return ""

def build_router_injection(routing):
    routing = normalize_routing_payload(routing)
    if not any(v for v in routing.values()): return ""
    return ('\n\n<internal_routing hidden="true">'
        f'<school primary="{routing.get("primary_school","")}" secondary="{routing.get("secondary_school","")}"/>'
        f'<technique>{routing.get("suggested_technique","")}</technique>'
        f'<task>{routing.get("clinical_task","")}</task>'
        f'<target>{routing.get("target","")}</target>'
        f'<depth>{routing.get("depth","")}</depth>'
        f'<reason>{routing.get("routing_reason","")}</reason>'
        '</internal_routing>'
        '\n<output_rule>不得出現Router/technique/school等系統字眼。自然語言。</output_rule>')

class TurnLogger:
    def __init__(self, user_id):
        self.session_id = datetime.now().strftime("%Y%m%d_%H%M%S")
        self.log_path = TURN_LOG_DIR / f"{user_id}_{self.session_id}.jsonl"
    def log(self, turn, user_msg, safety, emotion, routing, chunks_used, reply):
        routing = normalize_routing_payload(routing)
        entry = {"turn":turn,"ts":datetime.now().isoformat(),
            "user":user_msg[:200],
            "safety":{"level":safety.get("level","?")},
            "emotion":{"e":emotion.get("primary_emotion","?"),"i":emotion.get("intensity","?")} if emotion else {},
            "router":{"school":normalize_router_school_for_log(routing) or "?","task":routing.get("clinical_task",""),
                      "target":routing.get("target",""),"depth":routing.get("depth",""),
                      "search_query":routing.get("search_query","")} if routing else {},
            "chunks_used":chunks_used,
            "reply_preview":reply[:100]}
        with open(self.log_path,"a",encoding="utf-8") as f: f.write(json.dumps(entry,ensure_ascii=False)+"\n")

def parallel_analyze(client, user_input, ctx, session_risk, turn, wm, last_school):
    results = {"safety":None,"emotion":None,"routing":None}
    with ThreadPoolExecutor(max_workers=3) as ex:
        futures = {
            ex.submit(check_safety,client,user_input,ctx,session_risk):"safety",
            ex.submit(analyze_emotion,client,user_input):"emotion",
            ex.submit(route_agent,client,user_input,None,turn,wm,last_school):"routing",
        }
        for f in as_completed(futures):
            try: results[futures[f]] = f.result()
            except Exception: pass
    return results


# ╔══════════════════════════════════════════════════════════════╗
# ║  9. Streaming 輸出                                            ║
# ╚══════════════════════════════════════════════════════════════╝

def _build_system_payload(base_prompt, dynamic_prompt, enable_prompt_cache=True):
    if enable_prompt_cache and base_prompt:
        # Cache static core prompt; keep per-turn context in dynamic suffix.
        return [
            {"type":"text","text":base_prompt,"cache_control":{"type":"ephemeral"}},
            {"type":"text","text":dynamic_prompt or " "},
        ]
    full = (base_prompt or "").strip()
    if dynamic_prompt:
        full = (full + "\n\n" + dynamic_prompt).strip() if full else dynamic_prompt
    return full

def stream_reply(client, base_prompt, dynamic_prompt, messages, enable_prompt_cache=True):
    """★ 流式輸出：像真人打字逐字吐出，大幅提升陪伴感"""
    full = ""
    print("\n心靈嚮導：", end="", flush=True)
    system_payload = _build_system_payload(base_prompt, dynamic_prompt, enable_prompt_cache)
    headers = (
        {"anthropic-beta": PROMPT_CACHING_BETA}
        if enable_prompt_cache and base_prompt
        else None
    )
    try:
        with client.messages.stream(model=MODEL_CONFIG["primary"],max_tokens=MAX_TOKENS_REPLY,
                system=system_payload, messages=messages, extra_headers=headers) as stream:
            for text in stream.text_stream:
                print(text, end="", flush=True); full += text
        print("\n")
    except Exception as e:
        print(f"\n  ⚠ Stream 失敗，回退：{e}")
        try:
            # Fallback 1: keep streaming without prompt caching.
            fallback_stream_system = _build_system_payload(base_prompt, dynamic_prompt, enable_prompt_cache=False)
            with client.messages.stream(model=MODEL_CONFIG["primary"],max_tokens=MAX_TOKENS_REPLY,
                    system=fallback_stream_system, messages=messages) as stream:
                for text in stream.text_stream:
                    print(text, end="", flush=True); full += text
            print("\n")
            return full
        except Exception:
            pass
        try:
            # Fallback 2: non-streaming one-shot output.
            fallback_system = _build_system_payload(base_prompt, dynamic_prompt, enable_prompt_cache=False)
            resp = client.messages.create(model=MODEL_CONFIG["primary"],max_tokens=MAX_TOKENS_REPLY,
                system=fallback_system,messages=messages)
            full = resp.content[0].text; print(f"\n心靈嚮導：{full}\n")
        except Exception as e2: print(f"\n  ❌ {e2}\n"); return None
    return full


# ╔══════════════════════════════════════════════════════════════╗
# ║  10. 主程式                                                   ║
# ╚══════════════════════════════════════════════════════════════╝

INFORMED_CONSENT = """
╔══════════════════════════════════════════════════════════════════╗
║                    ⚠️  重要告知（知情同意書）                      ║
╟──────────────────────────────────────────────────────────────────╢
║  歡迎使用「心靈嚮導」AI 心理支持工具。                              ║
║                                                                  ║
║  1. 我是 AI，並非持照心理師或醫療人員。                             ║
║  2. 本工具不提供醫學診斷、藥物處方或臨床治療。                      ║
║  3. 如果您正處於危及生命的緊急情況，請立即撥打：                     ║
║     【台灣】1925  【中國】400-161-9995  【香港】2389 2222          ║
║  4. 對話內容會被系統記錄以改善服務。                               ║
║  5. 建議將本工具作為專業心理服務的輔助，而非替代。                   ║
╚══════════════════════════════════════════════════════════════════╝"""

OPENING = """嗨，歡迎你來到這裡 🌿

我是心靈嚮導，一個可以陪你聊聊心事的 AI 夥伴。
我不是心理師，無法做診斷或開處方，
但我學過很多心理學的方法，可以陪你一起探索你的想法和感受。
如果你需要更專業的幫助，我也會告訴你。

今天你想聊什麼呢？不管大小事都可以。"""

def load_system_prompt():
    if not os.path.exists(CORE_PROMPT_FILE): print(f"❌ {CORE_PROMPT_FILE}"); sys.exit(1)
    with open(CORE_PROMPT_FILE,"r",encoding="utf-8") as f: return f.read().strip()

def get_recent_context(history, n=8):
    recent = history[-n:] if len(history)>=n else history
    return "\n".join(f"{'用戶' if m['role']=='user' else '嚮導'}：{m['content'][:120]}" for m in recent)

def display_welcome():
    print("\n╔══════════════════════════════════════════════════╗")
    print("║      🌿  心 靈 嚮 導  v4.8 Beta  🌿            ║")
    print("║      身體覺察 + 移情/反移情反映 + Alliance Gating ║")
    print("║──────────────────────────────────────────────────║")
    print("║  exit/再見=結束  /summary  /case  /homework     ║")
    print("║  /emotion  /history  /phq9 /gad7 /who5  /reset  ║")
    print("╚══════════════════════════════════════════════════╝\n")

def run_consent(memory):
    if memory.profile.get("consent_given"): return True
    print(INFORMED_CONSENT)
    while True:
        a = input("請輸入「我同意」或「退出」：").strip()
        if a in ["我同意","同意","yes","I agree"]:
            memory.profile["consent_given"]=True
            memory.profile["consent_date"]=datetime.now().isoformat()
            memory.save(); print("\n✅ 感謝同意。\n"); return True
        elif a in ["退出","exit","quit","no"]:
            print("\n再見 🌱\n"); return False
        print("  請輸入「我同意」或「退出」")

def main():
    api_key = os.getenv("ANTHROPIC_API_KEY")
    if not api_key: print('❌ export ANTHROPIC_API_KEY="..."'); sys.exit(1)
    client = Anthropic(api_key=api_key)
    base_prompt = load_system_prompt()

    print("暱稱（Enter=預設）：", end="")
    user_id = input().strip() or "default"
    memory = MemoryManager(user_id)
    if not run_consent(memory): return
    display_welcome()

    # ★ RAG 初始化（graceful degradation）
    k_retriever = m_retriever = None
    try: k_retriever = KnowledgeRetriever(); print("📚 知識庫 RAG 已連接")
    except Exception: print("ℹ️  知識庫未建立（pip install chromadb && python rag_chunker.py）")
    try: m_retriever = MemoryRetriever(user_id=user_id); print("🧠 記憶 RAG 已連接")
    except Exception: print("ℹ️  記憶 RAG 未啟用（fallback 最近 3 筆）")

    turn_logger = TurnLogger(user_id)
    somatic_module = SomaticAwarenessModule()
    transference_module = TransferenceModule()

    if memory.profile["session_count"] > 0:
        print(f"📂 {memory.profile['session_count']} 次歷史")
        if memory.case.data.get("presenting_problem"):
            print(f"📋 {memory.case.data['presenting_problem']}")
        active = [h for h in memory.case.data.get("homework",[]) if h.get("status") in ("assigned","in_progress")]
        if active: print(f"📌 {len(active)} 筆待追蹤作業")
        print()

    history = [{"role":"assistant","content":OPENING}]
    turn = 0; session_risk = "low"; last_school = ""
    print(f"心靈嚮導：{OPENING}\n")

    while True:
        try: user_input = input("你：").strip()
        except (EOFError,KeyboardInterrupt): print("\n心靈嚮導：照顧好自己 🌱"); break
        if not user_input: continue

        # 結束
        if user_input.lower() in ["exit","bye","再見","結束","quit"]:
            print("\n心靈嚮導：謝謝你今天願意來到這裡。隨時回來 🌱\n")
            if len(history) >= 4:
                print("📝 摘要 + Case Formulation...")
                s = generate_summary(client, history)
                if s:
                    memory.add_session_summary(s)
                    print(f"   🎯 {s.get('main_topic','?')} | 🧠 {s.get('core_belief','?')}")
                    if m_retriever:
                        try: m_retriever.store_summary(s)
                        except Exception: pass
                memory.case.update_from_llm(client, history)
                if memory.case.data.get("formulation_narrative"):
                    print(f"   📖 {memory.case.data['formulation_narrative'][:80]}...")
            memory.save(); break

        # 指令
        if user_input=="/summary":
            if len(history)>=4:
                print("\n📝..."); s = generate_summary(client,history)
                if s:
                    for k,lb in [("main_topic","🎯"),("core_belief","🧠"),("schools_integration","🧩"),("key_insight","💡")]:
                        print(f"   {lb} {s.get(k,'?')}")
            else: print("  ⚠ 多聊一些")
            print(); continue
        if user_input=="/history":
            if memory.sessions:
                print(f"\n📚 {len(memory.sessions)} 次：")
                for i,s in enumerate(memory.sessions[-10:],1):
                    print(f"   {i}.[{s.get('timestamp','?')[:10]}] {s.get('main_topic','?')}")
            else: print("  📭")
            print(); continue
        if user_input=="/emotion": print(f"\n{memory.get_emotion_timeline()}\n"); continue
        if user_input=="/case":
            d = memory.case.data
            if d.get("presenting_problem"):
                print(f"\n📋 Case Formulation：")
                for k,lb in [("presenting_problem","主訴"),("formulation_narrative","概念化")]:
                    if d.get(k): print(f"   {lb}：{d[k]}")
                for k,lb in [("core_beliefs","信念"),("triggers","誘發"),("maintaining_factors","維持"),
                              ("protective_factors","保護"),("treatment_goals","目標")]:
                    if d.get(k): print(f"   {lb}：{', '.join(d[k])}")
            else: print("  📭 尚未建立")
            print(); continue
        if user_input=="/homework": print(f"\n{memory.case.get_homework_status()}\n"); continue
        if user_input in ["/phq9","/gad7","/who5"]:
            r = run_scale(user_input[1:])
            if r:
                memory.add_scale_result(r)
                history.append({"role":"user","content":f"[系統：{r['name']}={r['total_score']}/{r['max_score']}]"})
                dynamic_sys = memory.get_context_for_prompt()
                reply = stream_reply(
                    client, base_prompt, dynamic_sys, history, enable_prompt_cache=ENABLE_PROMPT_CACHING
                )
                if reply: history.append({"role":"assistant","content":reply})
            continue
        if user_input=="/reset":
            history=[{"role":"assistant","content":OPENING}]; turn=0; session_risk="low"; last_school=""
            print("  🔄 已重置\n"); continue

        # ══════════════ 核心對話 ══════════════
        turn += 1
        ctx = get_recent_context(history)
        wm_text = memory.get_working_memory_text()

        # Step 1-3：並行
        analysis = parallel_analyze(client, user_input, ctx, session_risk, turn, wm_text, last_school)
        safety = analysis["safety"] or {"level":"medium","source":"null"}
        emotion = analysis["emotion"]
        routing = analysis["routing"]

        # ★ 身體覺察 + 移情/反移情模組（單例）
        recent_ctx = get_recent_context(history, n=8)
        somatic_detection = somatic_module.detect(client, user_input, recent_ctx)
        trans_detection = transference_module.detect_transference(client, user_input, recent_ctx)
        counter_detection = transference_module.detect_countertransference(client, user_input, recent_ctx)

        # rupture/alliance gating：關係破裂時優先切換為人際修復軌
        if trans_detection.get("rupture_flag") in ("mild", "severe") or trans_detection.get("has_transference"):
            if routing is None:
                routing = {}
            routing["clinical_task"] = "intervention"
            routing["target"] = "interpersonal"
            routing["depth"] = "exploratory"
            routing["suggested_technique"] = "關係修復"

        if safety["level"]=="high":
            session_risk = "high"
            memory.profile["risk_history"].append({"date":datetime.now().isoformat(),"level":"high"})
            memory.save()
        if emotion: memory.add_emotion(emotion)
        if routing: last_school = routing.get("primary_school","")

        tags = []
        if emotion: tags.append(f"💭{emotion.get('primary_emotion','?')}({emotion.get('intensity','?')})")
        if routing:
            tags.append(f"🧭{routing.get('primary_school','?')}")
            ct = routing.get('clinical_task','')
            if ct: tags.append(f"📐{ct}/{routing.get('target','')}/{routing.get('depth','')}")
        if session_risk=="high": tags.append("🔴持續危機")
        if tags: print(f"  [{' | '.join(tags)}]")

        # Step 4：RAG 雙軌
        chunks_used = []; knowledge_text = ""; memory_rag_text = ""
        if k_retriever and routing:
            try: knowledge_text, chunks_used = k_retriever.retrieve(routing, fallback_query=user_input)
            except Exception: pass
        if m_retriever:
            try: memory_rag_text = m_retriever.retrieve(user_input)
            except Exception: pass

        # Step 5：動態 system prompt
        history.append({"role":"user","content":user_input})
        fresh = memory.get_context_for_prompt(memory_rag_text)
        cur_sys = ""
        if fresh: cur_sys += fresh
        if knowledge_text: cur_sys += knowledge_text
        cur_sys += build_safety_injection(safety, session_risk)
        cur_sys += build_router_injection(routing)
        # ★ 身體覺察指引 + 移情/反移情反映
        somatic_guidance = somatic_module.generate_guidance(client, user_input, somatic_detection)
        repair_guidance = transference_module.generate_repair_guidance(
            client, user_input, trans_detection, counter_detection
        )
        counter_reflect = transference_module.reflect_countertransference(
            client, user_input, counter_detection
        )
        cur_sys += somatic_guidance + repair_guidance + counter_reflect

        # 如果有身體訊號/移情/反移情，先準備作業，成功回覆後再落盤
        pending_repair_hw = None
        if (somatic_detection.get("has_somatic_signal") or
            trans_detection.get("has_transference") or
            counter_detection.get("has_countertransference")):
            pending_repair_hw = transference_module.create_repair_homework()

        # 壓縮
        msgs = history
        if len(history) > MAX_HISTORY_MESSAGES:
            head = history[:2]; tail = history[-(MAX_HISTORY_MESSAGES-4):]
            note = "[系統：中段已壓縮。"
            if memory.working_memory:
                wm = memory.working_memory[-1]
                if wm.get("topic"): note += f" 先前：{wm['topic']}。"
                if wm.get("core_belief"): note += f" 信念：{wm['core_belief']}。"
            note += "]"
            msgs = head + [{"role":"user","content":note},{"role":"assistant","content":"好的，延續脈絡。"}] + tail

        # Step 6：Streaming
        reply = stream_reply(
            client, base_prompt, cur_sys, msgs, enable_prompt_cache=ENABLE_PROMPT_CACHING
        )
        if not reply: history.pop(); continue
        history.append({"role":"assistant","content":reply})

        # Step 6.5：回覆成功後寫入修復作業（hash + 同週去重）
        if pending_repair_hw:
            existing = memory.case.data.get("homework", [])
            new_hash = pending_repair_hw.get("homework_hash", "")
            new_week = pending_repair_hw.get("week_key", "")
            dup = False
            for h in existing:
                if new_hash and h.get("homework_hash") == new_hash:
                    dup = True; break
                if (
                    h.get("technique") == pending_repair_hw.get("technique")
                    and h.get("week_key") == new_week
                ):
                    dup = True; break
            if not dup:
                memory.case.data.setdefault("homework", []).append(pending_repair_hw)
                memory.case.save()

        # 記錄移情與反移情
        if trans_detection.get("has_transference"):
            memory.case.update_case_formulation_with_transference(trans_detection)
        memory.case.record_countertransference(counter_detection)

        # Step 7：Turn Log
        turn_logger.log(turn, user_input, safety, emotion, routing, chunks_used, reply)

        # Step 8：摘要 + CF
        if len(history)>0 and len(history) % SUMMARY_INTERVAL == 0:
            print("  💭 更新 CF...")
            s = generate_summary(client, history)
            if s:
                memory.add_session_summary(s); print("  ✅")
                if m_retriever:
                    try: m_retriever.store_summary(s)
                    except Exception: pass
            memory.case.update_from_llm(client, history)
            if memory.case.data.get("formulation_narrative"):
                print(f"  📖 {memory.case.data['formulation_narrative'][:60]}...")
            print()
        memory.save()

if __name__ == "__main__":
    main()
