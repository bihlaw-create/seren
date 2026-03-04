# RAG 架構設計 v3.0 — 含引用來源標籤

## 核心改進：每個 Chunk 帶完整 Metadata

### Chunk 卡片結構
```json
{
  "doc_id": "school_2.1_cbt_distortions",
  "section": "2.1 CBT 認知行為治療",
  "subtopic": "認知扭曲類型",
  "text": "Aaron Beck 定義了多種認知扭曲...",
  "metadata": {
    "school": "CBT",
    "master": "Aaron Beck",
    "target_issues": ["災難化思維", "黑白思維", "以偏概全"],
    "technique_type": "assessment",
    "clinical_target": "cognition",
    "depth_level": "exploratory",
    "keywords": ["認知扭曲", "自動化思考"],
    "when_to_use": "用戶出現明顯認知扭曲模式",
    "contraindication": "極度情緒化時先穩定再分析"
  }
}
```

### 自動切片流程
```
system_prompt_counseling_agent.md
        │
        ▼
  rag_chunker.py（Claude 自動切片 + 標注 Metadata）
        │
        ▼
  knowledge_chunks.json（結構化卡片）
        │
        ▼
  Chroma / PGVector 向量化
```

### 生成指令
```bash
python rag_chunker.py
# → 自動產出 knowledge_chunks.json
```

## 引用來源標籤（Debug / 督導用）

### 注入 System Prompt 的格式
```xml
<retrieved_knowledge>
  <chunk doc_id="school_2.1_cbt_distortions"
         section="2.1 CBT"
         subtopic="認知扭曲"
         technique_type="assessment"
         confidence="0.87">
    Aaron Beck 定義了多種認知扭曲模式，包含災難化...
  </chunk>
  <chunk doc_id="school_2.9_adler_inferiority"
         section="2.9 Adler"
         subtopic="自卑情結"
         technique_type="psychoeducation"
         confidence="0.72">
    Adler 認為自卑感是人類共通的經驗...
  </chunk>
</retrieved_knowledge>
<source_rule>
以上引用來源僅供你內部參考以生成準確回應。
不要在回覆中提及 doc_id、section、chunk 等字眼。
如果檢索到的知識與用戶議題不相關，請忽略。
</source_rule>
```

### 督導回放功能

在 `sessions.json` 裡記錄每回合用到的 chunk：
```json
{
  "turn": 5,
  "user_message": "我覺得自己什麼都做不好",
  "chunks_used": [
    {"doc_id": "school_2.1_cbt_distortions", "confidence": 0.87},
    {"doc_id": "school_2.9_adler_inferiority", "confidence": 0.72}
  ],
  "router_decision": {
    "primary_school": "cbt",
    "clinical_task": "formulation",
    "target": "cognition",
    "depth": "exploratory"
  }
}
```

這讓督導可以回放：「這句話 AI 依據了哪些知識？Router 做了什麼決策？」

## 檢索函數（整合進 counseling_agent.py）

```python
class KnowledgeRetriever:
    def retrieve(self, query, routing=None, n_results=3):
        """
        根據用戶訊息 + Router 結果檢索知識片段
        返回帶 source attribution 的文字
        """
        # 構建查詢
        search_query = query
        
        # 用 Router 的 clinical_target 做 metadata 過濾
        where_filter = {}
        if routing:
            ct = routing.get("target", "")
            if ct:
                where_filter["clinical_target"] = ct
        
        results = self.collection.query(
            query_texts=[search_query],
            n_results=n_results,
            where=where_filter or None,
        )
        
        if not results["documents"][0]:
            return "", []
        
        # 格式化為帶來源標籤的注入文字
        parts = ["<retrieved_knowledge>"]
        chunks_meta = []
        
        for doc, meta, dist in zip(
            results["documents"][0],
            results["metadatas"][0],
            results["distances"][0],
        ):
            confidence = round(1 - dist, 2)
            doc_id = meta.get("doc_id", "unknown")
            section = meta.get("section", "")
            subtopic = meta.get("subtopic", "")
            
            parts.append(
                f'  <chunk doc_id="{doc_id}" section="{section}" '
                f'subtopic="{subtopic}" confidence="{confidence}">'
            )
            parts.append(f"    {doc[:600]}")
            parts.append("  </chunk>")
            
            chunks_meta.append({
                "doc_id": doc_id,
                "confidence": confidence,
            })
        
        parts.append("</retrieved_knowledge>")
        parts.append("<source_rule>")
        parts.append("以上引用來源僅供內部參考。不要在回覆中提及 doc_id、chunk 等字眼。")
        parts.append("</source_rule>")
        
        return "\n".join(parts), chunks_meta
```

## 在主迴圈中整合

```python
# Step 4: 動態重建 system prompt
fresh_mem = memory.get_context_for_prompt()
cur_system = base_prompt + "\n\n" + fresh_mem

# ★ RAG 檢索（帶來源標籤）
if retriever and routing:
    knowledge_text, chunks_used = retriever.retrieve(
        user_input, routing, n_results=2
    )
    if knowledge_text:
        cur_system += "\n\n" + knowledge_text
    # 記錄本回合用到的 chunks（督導回放用）
    turn_log["chunks_used"] = chunks_used

cur_system += safety_inj + router_inj
```

## Token 預算（v3.0）

| 組件 | Token | 說明 |
|------|-------|------|
| core_system_prompt | ~3,000 | 固定 |
| case_formulation | ~400 | 含作業追蹤 |
| long_term_memory | ~300 | 最近 3 session |
| working_memory | ~200 | 最近 5 筆 |
| retrieved_knowledge | ~800 | 2 chunks + 來源標籤 |
| safety_injection | 0-400 | 視風險 |
| router_injection | ~200 | 含 clinical_task |
| **合計** | **~5,300** | 遠低於 200K |

## 完整資料流

```
用戶："我覺得自己什麼都做不好"
     │
     ├─ 並行分析（ThreadPoolExecutor）
     │   ├─ 安全分類（含上下文）
     │   ├─ 情緒分析
     │   └─ Router（clinical_task=formulation, target=cognition, depth=exploratory）
     │
     ├─ RAG 檢索
     │   query: "覺得自己什麼都做不好" + target=cognition
     │   命中：cbt_distortions(0.87) + adler_inferiority(0.72)
     │   → 帶 doc_id 來源標籤注入 system prompt
     │
     ├─ System Prompt 組建
     │   = 核心人格 + case_formulation（含作業追蹤）
     │   + 記憶 + RAG 知識（帶來源）+ 安全 + Router
     │
     ├─ Claude 回應
     │
     └─ 定期更新
         ├─ 摘要 → sessions.json
         ├─ Case Formulation → case_formulation.json
         └─ 督導日誌 → chunks_used 記錄
```
