# 心靈嚮導 v4.8 beta — MVP-Ready 臨床級心理分析 Agent

## 架構總覽

```
[用戶輸入] → 並行分析（安全 + 情緒 + Router）
                                ↓
              ╔═══════════ 雙軌 RAG ═══════════╗
              ║ A: 知識庫 (ChromaDB)            ║
              ║    Router search_query          ║
              ║    + school 強制過濾             ║
              ║                                 ║
              ║ B: 記憶庫 (ChromaDB)            ║
              ║    語意檢索歷史摘要              ║
              ╚═════════════════════════════════╝
                                ↓
              動態 System Prompt 組建
              = 核心人格（Rogers）
              + Case Formulation（含作業追蹤）
              + 軌道 B 記憶
              + 軌道 A 督導耳語（Supervisor's Whisper）
              + 安全注入 + Router 注入
                                ↓
              Claude Streaming 流式輸出 →→→ 逐字吐出
                                ↓
              Turn-Level 督導回放 Log
```

## 檔案結構

```
counseling_agent.py              ← 主程式 v4.8 beta（850 行）
core_system_prompt.txt           ← 純淨核心人格 Prompt
system_prompt_counseling_agent.md ← 知識庫原始素材（14 學派）
rag_chunker.py                   ← LLM 自動切片 → JSON + ChromaDB
data_contract.py                ← ★ Router/RAG 共用資料契約正規化
data_contract.md                ← 契約欄位與枚舉說明（v1）
rag_architecture.md              ← RAG 設計文件
soul_atlas_dashboard.jsx         ← ★「心靈圖鑑」UI 儀表板
README.md                        ← 本文件

memory/{user_id}/
  ├── profile.json               ← 用戶畫像 + 知情同意
  ├── sessions.json              ← 歷史摘要
  ├── emotions.json              ← 情緒時間線
  ├── scales.json                ← 量表紀錄
  └── case_formulation.json      ← 個案概念化狀態機

chroma_db/                       ← ChromaDB 向量庫（自動生成）
turn_logs/                       ← 督導回放 JSONL 日誌
knowledge_chunks.json            ← 知識卡片 JSON（人可讀備份）
```

## 快速啟動

```bash
# 1. 安裝依賴
pip install anthropic
pip install chromadb sentence-transformers  # 啟用 RAG（可選）
pip install fastapi uvicorn
# 或：pip install -r requirements-web.txt

# 2. 設定 API Key
export ANTHROPIC_API_KEY="sk-ant-..."

# 3. 建立知識庫向量（首次）
python rag_chunker.py
#   → 自動切片 14 學派 → knowledge_chunks.json → ChromaDB

# 4. 啟動
python counseling_agent.py

# 可選：已有 JSON 想匯入 ChromaDB
python rag_chunker.py --load-json knowledge_chunks.json
```

> 若你是從舊版升級：v4.8 beta 現在使用 `school_id` 作為學派過濾欄位，請重新執行一次 `python rag_chunker.py` 以重建 ChromaDB metadata。

## Web App（FastAPI + WebSocket）

已提供 Web 版本：
- 後端：`web_app.py`
- 前端：`web/index.html`

啟動方式：

```bash
export ANTHROPIC_API_KEY="sk-ant-..."
uvicorn web_app:app --host 0.0.0.0 --port 8000 --reload
```

開啟：
- `http://localhost:8000`

功能：
- 首次登入兩個動態圖形選擇（線條立體多邊型 / 彩色立體雲）
- 選完進入聊天輸入欄（OpenAI-style input bar）
- WebSocket 即時對話
- 中英雙語 UI 切換（zh/en）

## v4.8 beta 升級清單

| # | 升級 | 說明 |
|---|------|------|
| 1 | **RAG Runtime** | KnowledgeRetriever 即時檢索 + 學派強制過濾 |
| 2 | **記憶 RAG** | MemoryRetriever 語意檢索歷史（取代硬塞 3 筆） |
| 3 | **Streaming** | `stream=True` 流式輸出，像真人打字 |
| 4 | **Turn Log** | 每回合記 chunks_used / router_decision（JSONL） |
| 5 | **search_query** | Router 輸出 RAG 專用檢索語句 |
| 6 | **督導耳語** | RAG 結果包裝為內部指引，禁止教科書語氣 |
| 7 | **知情同意** | 首次使用前強制確認（不可跳過） |
| 8 | **心靈圖鑑** | React 視覺化儀表板 |
| 9 | **ChromaDB 寫入** | rag_chunker 直接建向量庫 |

## 沿用 v3.0 功能

| 功能 | 說明 |
|------|------|
| 持續性危機模式 | session_risk 只升不降 |
| 安全 fail→medium | 分類器異常不默認 low |
| 並行化 | ThreadPoolExecutor 3 路 |
| Case Formulation | 9 欄位狀態機 |
| 結構化作業 | technique/frequency/success_criteria |
| 臨床 Router | clinical_task/target/depth 三維分流 |
| 量表 | PHQ-9 / GAD-7 / WHO-5 |

## 指令

| 指令 | 功能 |
|------|------|
| exit/再見 | 結束（自動摘要 + CF + 記憶寫入） |
| /summary | 個案概念化摘要 |
| /case | 查看 Case Formulation |
| /homework | 作業追蹤 |
| /emotion | 情緒時間線 |
| /history | 歷史 |
| /phq9 /gad7 /who5 | 量表 |
| /reset | 重置對話 |

## 督導回放 Log

每回合自動寫入 `turn_logs/{user}_{session}.jsonl`：
```json
{
  "turn": 3,
  "ts": "2026-03-04T14:30:00",
  "user": "我覺得自己什麼都做不好",
  "safety": {"level": "low"},
  "emotion": {"e": "sadness", "i": 7},
  "router": {
    "school": "cbt", "task": "formulation",
    "target": "cognition", "depth": "exploratory",
    "search_query": "以偏概全認知重構"
  },
  "chunks_used": [
    {"doc_id": "school_2.1_cbt_distortions", "confidence": 0.87}
  ],
  "reply_preview": "你說覺得自己什麼都做不好..."
}
```

## 「心靈圖鑑」UI

`soul_atlas_dashboard.jsx` — React 組件：
- **總覽**：概念化摘要、主訴、統計、進度
- **信念地圖**：核心信念、應對姿態、誘發/維持/保護因子
- **練習任務**：作業追蹤（進度環 + 狀態卡片）
- **情緒旅程**：波動圖、調色盤、量表趨勢

前端整合：API 讀取 case_formulation.json + emotions.json 替換 DEMO_DATA。

## Graceful Degradation

- 無 ChromaDB → 退回 core prompt 內建知識
- 無記憶 RAG → 最近 3 筆 session
- Streaming 失敗 → 一次性輸出
- 安全分類器失敗 → 默認 medium
