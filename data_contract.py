#!/usr/bin/env python3
"""
Shared data contract for routing and RAG metadata.
"""

from __future__ import annotations

import re
from typing import Any

# Canonical IDs used across Router -> RAG -> logs.
CANONICAL_SCHOOL_IDS = {
    "rogers",
    "cbt",
    "dbt",
    "act",
    "existential",
    "psychodynamic",
    "family_systems",
    "rebt",
    "behavioral",
    "adlerian",
    "horney",
    "erikson",
    "maslow",
    "emdr_referral",
    "kahneman",
}

CANONICAL_TASKS = {"assessment", "formulation", "intervention", "relapse_prevention"}
CANONICAL_TARGETS = {"cognition", "emotion", "interpersonal", "behavior", "meaning"}
CANONICAL_DEPTHS = {"supportive", "exploratory", "interpretive"}
CANONICAL_PHASES = {"listening", "exploring", "action", "closing"}

SCHOOL_ALIASES = {
    # rogers
    "rogers": "rogers",
    "humanistic": "rogers",
    "person_centered": "rogers",
    "person-centred": "rogers",
    "person-centered": "rogers",
    "人本": "rogers",
    "羅傑斯": "rogers",
    # cbt
    "cbt": "cbt",
    "cognitive_behavioral_therapy": "cbt",
    "cognitive_behavior_therapy": "cbt",
    "認知行為治療": "cbt",
    "認知行為": "cbt",
    # dbt
    "dbt": "dbt",
    "dialectical_behavior_therapy": "dbt",
    "辯證行為治療": "dbt",
    # act
    "act": "act",
    "acceptance_commitment_therapy": "act",
    "acceptance_and_commitment_therapy": "act",
    "接受與承諾療法": "act",
    # existential
    "existential": "existential",
    "existential_therapy": "existential",
    "存在治療": "existential",
    "意義治療": "existential",
    # psychodynamic
    "psychodynamic": "psychodynamic",
    "psychoanalytic": "psychodynamic",
    "精神動力": "psychodynamic",
    # family systems
    "family_systems": "family_systems",
    "family_system": "family_systems",
    "family": "family_systems",
    "家庭系統": "family_systems",
    # rebt
    "rebt": "rebt",
    "理性情緒行為治療": "rebt",
    # behavioral
    "behavioral": "behavioral",
    "behavioural": "behavioral",
    "behaviorism": "behavioral",
    "行為主義": "behavioral",
    # adlerian
    "adlerian": "adlerian",
    "adler": "adlerian",
    "個體心理學": "adlerian",
    # horney
    "horney": "horney",
    "karen_horney": "horney",
    # erikson
    "erikson": "erikson",
    "psychosocial": "erikson",
    "心理社會發展": "erikson",
    # maslow
    "maslow": "maslow",
    "needs_hierarchy": "maslow",
    "需求層次": "maslow",
    # emdr
    "emdr_referral": "emdr_referral",
    "emdr": "emdr_referral",
    # kahneman
    "kahneman": "kahneman",
    "dual_system": "kahneman",
    "雙系統": "kahneman",
}


def _norm(value: Any) -> str:
    if value is None:
        return ""
    text = str(value).strip().lower()
    text = text.replace("&", " and ")
    text = re.sub(r"[／/]+", "_", text)
    text = re.sub(r"[\s\-]+", "_", text)
    text = re.sub(r"[^a-z0-9_\u4e00-\u9fff]+", "", text)
    return text


def normalize_school_id(value: Any) -> str:
    raw = _norm(value)
    if not raw:
        return ""
    mapped = SCHOOL_ALIASES.get(raw, raw)
    if mapped in CANONICAL_SCHOOL_IDS:
        return mapped
    # Heuristic fallback for mixed strings like "CBT 認知行為治療".
    for key, target in SCHOOL_ALIASES.items():
        if key and key in raw:
            return target
    return ""


def normalize_enum(value: Any, allowed: set[str], default: str = "") -> str:
    norm = _norm(value)
    return norm if norm in allowed else default


def normalize_routing_payload(routing: dict[str, Any] | None) -> dict[str, Any]:
    base = {
        "primary_school": "",
        "secondary_school": "",
        "routing_reason": "",
        "suggested_technique": "",
        "phase": "",
        "clinical_task": "",
        "target": "",
        "depth": "",
        "search_query": "",
    }
    if not isinstance(routing, dict):
        return base

    out = dict(base)
    out.update({k: routing.get(k, "") for k in base.keys()})
    out["primary_school"] = normalize_school_id(out["primary_school"])
    out["secondary_school"] = normalize_school_id(out["secondary_school"])
    out["phase"] = normalize_enum(out["phase"], CANONICAL_PHASES)
    out["clinical_task"] = normalize_enum(out["clinical_task"], CANONICAL_TASKS)
    out["target"] = normalize_enum(out["target"], CANONICAL_TARGETS)
    out["depth"] = normalize_enum(out["depth"], CANONICAL_DEPTHS)
    out["search_query"] = str(out["search_query"]).strip()[:64]
    out["routing_reason"] = str(out["routing_reason"]).strip()[:120]
    out["suggested_technique"] = str(out["suggested_technique"]).strip()[:80]
    return out


def normalize_chunk_school_fields(meta: dict[str, Any] | None) -> tuple[str, str]:
    if not isinstance(meta, dict):
        return "", ""
    school_label = str(meta.get("school", "")).strip()
    school_id = normalize_school_id(meta.get("school", ""))
    return school_id, school_label


def normalize_router_school_for_log(meta: dict[str, Any] | None) -> str:
    if not isinstance(meta, dict):
        return ""
    return normalize_school_id(meta.get("primary_school", ""))
