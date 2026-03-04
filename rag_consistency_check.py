#!/usr/bin/env python3
"""
RAG data consistency checks for soul_weaver.

Checks:
1) knowledge_chunks.json schema + metadata contract
2) school_id normalization consistency (raw school -> canonical)
3) optional ChromaDB metadata consistency (if chroma_db exists)
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from data_contract import CANONICAL_SCHOOL_IDS, normalize_school_id


ROOT = Path(".")
KNOWLEDGE_JSON = ROOT / "knowledge_chunks.json"
CHROMA_DB = ROOT / "chroma_db"
COLLECTION = "counseling_knowledge"


def ok(msg: str) -> None:
    print(f"[PASS] {msg}")


def warn(msg: str) -> None:
    print(f"[WARN] {msg}")


def fail(msg: str) -> None:
    print(f"[FAIL] {msg}")


def check_knowledge_json() -> int:
    errors = 0
    if not KNOWLEDGE_JSON.exists():
        warn("knowledge_chunks.json not found; skip JSON checks.")
        return errors

    try:
        chunks = json.loads(KNOWLEDGE_JSON.read_text(encoding="utf-8"))
    except Exception as exc:
        fail(f"knowledge_chunks.json parse error: {exc}")
        return 1

    if not isinstance(chunks, list):
        fail("knowledge_chunks.json root must be a list.")
        return 1
    ok(f"knowledge_chunks.json parsed ({len(chunks)} chunks).")

    required_top = ("doc_id", "section", "subtopic")
    required_meta = (
        "school",
        "master",
        "technique_type",
        "clinical_target",
        "depth_level",
    )
    missing_top = 0
    missing_meta = 0
    invalid_school = 0
    empty_text = 0

    for idx, c in enumerate(chunks):
        if not isinstance(c, dict):
            errors += 1
            fail(f"chunk[{idx}] is not an object.")
            continue

        for k in required_top:
            if not c.get(k):
                missing_top += 1

        text = c.get("text", c.get("content", ""))
        if not str(text).strip():
            empty_text += 1

        meta = c.get("metadata", {})
        if not isinstance(meta, dict):
            missing_meta += len(required_meta)
            continue
        for k in required_meta:
            if meta.get(k) in (None, ""):
                missing_meta += 1

        school_raw = meta.get("school", "")
        school_id = normalize_school_id(school_raw)
        if school_id not in CANONICAL_SCHOOL_IDS:
            invalid_school += 1

    if missing_top:
        errors += 1
        fail(f"missing required top-level fields count: {missing_top}")
    else:
        ok("all chunks include required top-level fields.")

    if empty_text:
        errors += 1
        fail(f"chunks with empty text/content: {empty_text}")
    else:
        ok("all chunks contain text/content.")

    if missing_meta:
        errors += 1
        fail(f"missing required metadata fields count: {missing_meta}")
    else:
        ok("all chunks include required metadata fields.")

    if invalid_school:
        errors += 1
        fail(f"chunks with non-canonical/unknown school mapping: {invalid_school}")
    else:
        ok("all chunk metadata.school values map to canonical school_id.")

    return errors


def check_chroma() -> int:
    errors = 0
    if not CHROMA_DB.exists():
        warn("chroma_db not found; skip Chroma checks.")
        return errors

    try:
        import chromadb
    except Exception as exc:
        warn(f"chromadb unavailable ({exc}); skip Chroma checks.")
        return errors

    try:
        client = chromadb.PersistentClient(path=str(CHROMA_DB))
        col = client.get_collection(name=COLLECTION)
    except Exception as exc:
        fail(f"cannot open Chroma collection '{COLLECTION}': {exc}")
        return 1

    count = col.count()
    if count <= 0:
        fail("Chroma collection is empty.")
        return 1
    ok(f"Chroma collection '{COLLECTION}' count: {count}")

    n = min(200, count)
    sample = col.get(limit=n, include=["metadatas"])
    metas = sample.get("metadatas") or []
    if not metas:
        fail("Chroma returned no metadata in sample.")
        return 1

    missing_school_id = 0
    non_canonical_school_id = 0
    for m in metas:
        sid = (m or {}).get("school_id", "")
        if not sid:
            missing_school_id += 1
            continue
        if sid not in CANONICAL_SCHOOL_IDS:
            non_canonical_school_id += 1

    if missing_school_id:
        errors += 1
        fail(f"sample rows missing school_id: {missing_school_id}/{len(metas)}")
    else:
        ok("sample rows all include school_id.")

    if non_canonical_school_id:
        errors += 1
        fail(f"sample rows with non-canonical school_id: {non_canonical_school_id}/{len(metas)}")
    else:
        ok("sample school_id values are canonical.")

    return errors


def main() -> int:
    print("=== RAG Consistency Check ===")
    errors = 0
    errors += check_knowledge_json()
    errors += check_chroma()
    print("=============================")
    if errors:
        fail(f"completed with {errors} error group(s).")
        return 1
    ok("all available checks passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
