#!/usr/bin/env python3
"""
RAG 知識庫自動切片工具
========================
把 system_prompt_counseling_agent.md → 結構化 JSON Chunk 卡片

每張卡片帶豐富 Metadata：
  - doc_id / section / subtopic（引用來源標籤）
  - target_issue：適用的心理議題
  - school / master：學派和大師
  - technique_type：技術類型
  - clinical_target：cognition/emotion/interpersonal/behavior/meaning
  - depth_level：supportive/exploratory/interpretive
  - keywords：語意檢索關鍵字

使用方式：
  pip install anthropic
  export ANTHROPIC_API_KEY="your-key"
  python rag_chunker.py
"""

import os, sys, json
from pathlib import Path
from data_contract import normalize_school_id

try:
    from anthropic import Anthropic
except ImportError:
    print("pip install anthropic")
    sys.exit(1)

# ═══════════════════════════════════════════
# LLM 自動 Chunk 生成 Prompt
# ═══════════════════════════════════════════

CHUNK_GENERATION_PROMPT = """你是一位心理治療知識庫的結構化標注專家。

我會給你一段心理治療學派的知識文本。請你：
1. 把文本切成 3-8 個「知識卡片」（chunk）
2. 每張卡片要帶有豐富的 Metadata，讓向量檢索能精準命中

每張卡片的 JSON 格式：
{
  "doc_id": "school_2.1_cbt",
  "section": "2.1 CBT 認知行為治療",
  "subtopic": "認知扭曲類型",
  "text": "卡片的知識內容（150-400 字，完整語句）",
  "metadata": {
    "school": "cbt",
    "master": "Aaron Beck",
    "target_issues": ["自我批評", "災難化思維", "黑白思維", "過度概化"],
    "technique_type": "assessment/intervention/psychoeducation/exercise",
    "clinical_target": "cognition/emotion/interpersonal/behavior/meaning",
    "depth_level": "supportive/exploratory/interpretive",
    "keywords": ["認知扭曲", "自動化思考", "蘇格拉底式提問"],
    "when_to_use": "當用戶出現明顯的認知扭曲模式，例如以偏概全、災難化",
    "contraindication": "用戶極度情緒化時不適合立即做認知分析，先穩定情緒"
  }
}

切片原則：
1. 一張卡片 = 一個可獨立使用的知識單元（不能太碎也不能太長）
2. target_issues 要盡量具體：不是「認知問題」而是「災難化思維」「以偏概全」
3. when_to_use 和 contraindication 是 Router 做決策的關鍵，務必寫清楚
4. technique_type 分類：
   - assessment：用來評估/辨識的技術
   - intervention：用來改變/介入的技術
   - psychoeducation：心理教育/知識解釋
   - exercise：可以指派給用戶的練習/作業
5. 每張卡片的 text 要是自然語言，可以直接注入 system prompt
6. metadata.school 必須使用以下 canonical id 之一：
   rogers,cbt,dbt,act,existential,psychodynamic,family_systems,rebt,
   behavioral,adlerian,horney,erikson,maslow,emdr_referral,kahneman

只回傳 JSON 陣列，不加其他文字。

以下是需要切片的知識文本：

"""


def read_knowledge_base(md_path: str) -> list[str]:
    """把 .md 按學派區塊分割"""
    text = Path(md_path).read_text(encoding="utf-8")
    import re
    # 按 ### 2.x 分割
    sections = re.split(r'(### 2\.\d+ .+)', text)
    chunks = []
    for i in range(1, len(sections), 2):
        header = sections[i].strip()
        body = sections[i + 1].strip() if i + 1 < len(sections) else ""
        if body:
            chunks.append(f"{header}\n\n{body}")
    return chunks


def generate_chunks_for_section(client: Anthropic, section_text: str) -> list[dict]:
    """用 Claude 自動生成結構化 Chunk 卡片"""
    # 截斷過長的 section（避免超 token）
    truncated = section_text[:6000]

    try:
        resp = client.messages.create(
            model="claude-sonnet-4-6",
            max_tokens=4096,
            messages=[{"role": "user", "content": CHUNK_GENERATION_PROMPT + truncated}]
        )
        raw = resp.content[0].text.strip()
        # 清理 markdown 包裝
        import re
        raw = re.sub(r"```json\s*|```\s*", "", raw)
        chunks = json.loads(raw)
        if isinstance(chunks, list):
            return chunks
    except Exception as e:
        print(f"  ⚠ 切片失敗：{e}")
    return []


def main():
    api_key = os.getenv("ANTHROPIC_API_KEY")
    if not api_key:
        print("❌ export ANTHROPIC_API_KEY=...")
        sys.exit(1)

    client = Anthropic(api_key=api_key)
    md_path = "system_prompt_counseling_agent.md"

    if not os.path.exists(md_path):
        print(f"❌ 找不到 {md_path}")
        sys.exit(1)

    print("📚 讀取知識庫...")
    sections = read_knowledge_base(md_path)
    print(f"   找到 {len(sections)} 個學派區塊")

    all_chunks = []
    for i, section in enumerate(sections, 1):
        title = section.split("\n")[0][:60]
        print(f"\n🔧 [{i}/{len(sections)}] 處理：{title}")
        chunks = generate_chunks_for_section(client, section)
        print(f"   → 生成 {len(chunks)} 張知識卡片")
        all_chunks.extend(chunks)

    # ── Step 1：寫出 JSON（備份 + 可人工審閱）──
    output_path = "knowledge_chunks.json"
    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(all_chunks, f, ensure_ascii=False, indent=2)
    print(f"\n💾 JSON 備份：{output_path}（{len(all_chunks)} 張卡片）")

    # ── Step 2：寫入 ChromaDB 向量庫 ──
    try:
        import chromadb
        from chromadb.utils import embedding_functions
    except ImportError:
        print("\n⚠️  chromadb 未安裝，跳過向量化。執行：")
        print("   pip install chromadb sentence-transformers")
        print(f"   JSON 已產出，可稍後用 load_json_to_chroma() 匯入。")
        _print_stats(all_chunks)
        return

    CHROMA_DB_PATH = "./chroma_db"
    COLLECTION_NAME = "counseling_knowledge"
    EMBED_MODEL = "paraphrase-multilingual-MiniLM-L12-v2"

    print(f"\n🔗 連接 ChromaDB（{CHROMA_DB_PATH}）...")
    chroma_client = chromadb.PersistentClient(path=CHROMA_DB_PATH)
    embed_fn = embedding_functions.SentenceTransformerEmbeddingFunction(model_name=EMBED_MODEL)

    # 刪除舊 collection 重建（全量替換）
    try:
        chroma_client.delete_collection(name=COLLECTION_NAME)
        print("   🗑️ 清除舊知識庫")
    except Exception:
        pass

    collection = chroma_client.create_collection(name=COLLECTION_NAME, embedding_function=embed_fn)
    print(f"   ✅ 建立 collection: {COLLECTION_NAME}")

    # 批量寫入
    ids, docs, metas = [], [], []
    for c in all_chunks:
        doc_id = c.get("doc_id", f"chunk_{len(ids)}")
        text = c.get("text", c.get("content", ""))
        if not text:
            continue
        meta = c.get("metadata", {})
        school_label = str(meta.get("school", ""))
        school_id = normalize_school_id(school_label)
        # ChromaDB metadata 只支援 str/int/float，要展平
        flat_meta = {
            "doc_id": doc_id,
            "section": c.get("section", ""),
            "subtopic": c.get("subtopic", ""),
            "school": school_id,
            "school_id": school_id,
            "school_label": school_label[:120],
            "master": str(meta.get("master", "")),
            "technique_type": str(meta.get("technique_type", "")),
            "clinical_target": str(meta.get("clinical_target", "")),
            "depth_level": str(meta.get("depth_level", "")),
            "when_to_use": str(meta.get("when_to_use", ""))[:500],
            "contraindication": str(meta.get("contraindication", ""))[:500],
            "target_issues": ", ".join(meta.get("target_issues", [])),
            "keywords": ", ".join(meta.get("keywords", [])),
        }
        ids.append(doc_id)
        docs.append(text[:2000])  # Chroma 建議不超過 2K
        metas.append(flat_meta)

    # 分批寫入（ChromaDB 限制每批 ~5000）
    BATCH = 100
    for start in range(0, len(ids), BATCH):
        end = min(start + BATCH, len(ids))
        collection.upsert(ids=ids[start:end], documents=docs[start:end], metadatas=metas[start:end])
        print(f"   📦 寫入 {start+1}-{end}/{len(ids)}")

    print(f"\n✅ 向量庫建立完成！共 {collection.count()} 筆")
    print(f"   路徑：{CHROMA_DB_PATH}")

    # ── 統計 ──
    _print_stats(all_chunks)


def _print_stats(all_chunks):
    """列印知識庫統計"""
    schools = set()
    targets = set()
    for c in all_chunks:
        meta = c.get("metadata", {})
        schools.add(meta.get("school", "?"))
        targets.update(meta.get("target_issues", []))
    print(f"\n📊 統計：")
    print(f"   學派：{', '.join(sorted(schools))}")
    print(f"   議題標籤：{len(targets)} 種")
    if all_chunks:
        print(f"\n📝 範例卡片：")
        print(json.dumps(all_chunks[0], ensure_ascii=False, indent=2)[:500])


def load_json_to_chroma(json_path="knowledge_chunks.json"):
    """獨立工具：把已有的 JSON 卡片匯入 ChromaDB（不需重新呼叫 Claude）"""
    import chromadb
    from chromadb.utils import embedding_functions

    with open(json_path, "r", encoding="utf-8") as f:
        chunks = json.load(f)
    print(f"📚 載入 {len(chunks)} 張卡片")

    client = chromadb.PersistentClient(path="./chroma_db")
    embed_fn = embedding_functions.SentenceTransformerEmbeddingFunction(
        model_name="paraphrase-multilingual-MiniLM-L12-v2")
    try: client.delete_collection("counseling_knowledge")
    except Exception: pass
    col = client.create_collection("counseling_knowledge", embedding_function=embed_fn)

    ids, docs, metas = [], [], []
    for c in chunks:
        did = c.get("doc_id", f"chunk_{len(ids)}")
        text = c.get("text", c.get("content", ""))
        if not text: continue
        m = c.get("metadata", {})
        school_label = str(m.get("school",""))
        school_id = normalize_school_id(school_label)
        ids.append(did)
        docs.append(text[:2000])
        metas.append({"doc_id": did, "section": c.get("section",""), "subtopic": c.get("subtopic",""),
            "school": school_id, "school_id": school_id, "school_label": school_label[:120],
            "master": str(m.get("master","")),
            "technique_type": str(m.get("technique_type","")),
            "clinical_target": str(m.get("clinical_target","")),
            "target_issues": ", ".join(m.get("target_issues",[])),
            "keywords": ", ".join(m.get("keywords",[]))})

    for s in range(0, len(ids), 100):
        e = min(s+100, len(ids))
        col.upsert(ids=ids[s:e], documents=docs[s:e], metadatas=metas[s:e])
    print(f"✅ 寫入 {col.count()} 筆到 ChromaDB")


if __name__ == "__main__":
    import sys
    if len(sys.argv) > 1 and sys.argv[1] == "--load-json":
        load_json_to_chroma(sys.argv[2] if len(sys.argv) > 2 else "knowledge_chunks.json")
    else:
        main()
