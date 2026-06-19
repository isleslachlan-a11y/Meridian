"""
Meridian training data exporter.

Converts accumulated usage logs into ML training formats after a collection period.

Three export formats:
  1. Embedding fine-tuning pairs (MultipleNegativesRankingLoss format)
  2. Intent classifier labelled data (CSV)
  3. Correction pairs for DPO/RLHF-style training (prompt/chosen/rejected)

Usage:
  python -c "from utils.training_data_exporter import export_all_training_data; export_all_training_data()"
"""

from __future__ import annotations

import csv
import json
import os
from pathlib import Path
from typing import Optional

from utils.usage_logger import USAGE_LOG_FILE, RETRIEVED_CHUNKS_LOG, CORRECTIONS_LOG

_OUTPUT_DIR = "training_data"

# Intent inference: map tool name → intent label
_TOOL_INTENT_MAP = {
    "pipe_sizing_calculator": "pipe_sizing",
    "ventilation_calculator": "ventilation_calc",
    "psychrometric_calculator": "psychrometric_calc",
    "stormwater_calculator": "stormwater_calc",
    "hot_water_calculator": "hot_water_calc",
    "drainage_calculator": "drainage_calc",
    "refrigerant_charge_calculator": "refrigerant_calc",
}

# Training readiness thresholds
_THRESHOLDS = {
    "Embedding fine-tuning": (500, "Requires rated query-chunk pairs"),
    "Intent classifier": (300, "Requires queries with tool call logs"),
    "Correction fine-tuning": (50, "Requires engineer corrections"),
}


# ── Data loading ──────────────────────────────────────────────────────────────

def load_all_events() -> dict:
    """Load and organise all log events by type.

    Returns:
        {
          "query_responses": list[dict],
          "feedback":        list[dict],
          "corrections":     list[dict],
          "chunk_retrievals": list[dict],
        }
    All query_responses have their feedback and chunks joined in-place via log_id.
    """
    query_responses: list[dict] = []
    feedback_events: list[dict] = []

    if os.path.exists(USAGE_LOG_FILE):
        with open(USAGE_LOG_FILE, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    entry = json.loads(line)
                except json.JSONDecodeError:
                    continue
                event = entry.get("event", "")
                if event == "query_response":
                    query_responses.append(entry)
                elif event == "feedback":
                    feedback_events.append(entry)

    corrections: list[dict] = []
    if os.path.exists(CORRECTIONS_LOG):
        with open(CORRECTIONS_LOG, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    corrections.append(json.loads(line))
                except json.JSONDecodeError:
                    continue

    chunk_retrievals: list[dict] = []
    if os.path.exists(RETRIEVED_CHUNKS_LOG):
        with open(RETRIEVED_CHUNKS_LOG, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    chunk_retrievals.append(json.loads(line))
                except json.JSONDecodeError:
                    continue

    # Join feedback and chunks into query_response records by log_id
    feedback_by_id: dict[str, list] = {}
    for fb in feedback_events:
        lid = fb.get("log_id", "")
        feedback_by_id.setdefault(lid, []).append(fb)

    chunks_by_id: dict[str, list] = {}
    for cr in chunk_retrievals:
        lid = cr.get("log_id", "")
        chunks_by_id.setdefault(lid, []).append(cr)

    for qr in query_responses:
        lid = qr.get("log_id", "")
        qr["_feedback"] = feedback_by_id.get(lid, [])
        qr["_chunks"] = chunks_by_id.get(lid, [])

    return {
        "query_responses": query_responses,
        "feedback": feedback_events,
        "corrections": corrections,
        "chunk_retrievals": chunk_retrievals,
    }


# ── Export format 1: Embedding fine-tuning pairs ──────────────────────────────

def export_embedding_training_pairs(
    output_path: str = os.path.join(_OUTPUT_DIR, "embedding_pairs.jsonl"),
    min_positive_score: float = 1.0,
    include_hard_negatives: bool = True,
) -> dict:
    """Export query-chunk pairs for bge-small-en-v1.5 fine-tuning.

    Positive pairs: queries with positive feedback + their top retrieved chunk.
    Negative pairs: queries with negative feedback + their top retrieved chunk.
    Hard negatives: high-scoring chunks from different source documents.

    Output JSONL (MultipleNegativesRankingLoss format):
      {"query": str, "positive": str, "negative": str}

    Also exports a CSV compatible with sentence_transformers InputExample:
      query, positive_passage, negative_passage
    """
    os.makedirs(_OUTPUT_DIR, exist_ok=True)
    events = load_all_events()

    positive_pairs: list[tuple[str, str]] = []   # (query, chunk_text)
    negative_pairs: list[tuple[str, str]] = []

    for qr in events["query_responses"]:
        query = qr.get("query", "")
        if not query:
            continue
        chunks = qr.get("_chunks", [])
        if not chunks:
            continue

        # Get the best chunk for this query (highest score)
        all_chunk_items = []
        for chunk_record in chunks:
            for chunk in chunk_record.get("chunks", []):
                all_chunk_items.append(chunk)
        if not all_chunk_items:
            continue

        best_chunk = max(all_chunk_items, key=lambda c: c.get("score", 0))
        chunk_text = best_chunk.get("text", "")[:500]
        if not chunk_text:
            continue

        feedback_list = qr.get("_feedback", [])
        ratings = [fb.get("rating") for fb in feedback_list]

        if "positive" in ratings:
            positive_pairs.append((query, chunk_text))
        elif "negative" in ratings:
            negative_pairs.append((query, chunk_text))

    # Build hard negatives: for each positive pair, find a chunk from a
    # different source document as the negative example
    hard_negative_map: dict[str, str] = {}
    if include_hard_negatives:
        all_source_chunks: list[tuple[str, str]] = []  # (source_file, text)
        for qr in events["query_responses"]:
            for chunk_record in qr.get("_chunks", []):
                for chunk in chunk_record.get("chunks", []):
                    src = chunk.get("source_file", "")
                    txt = chunk.get("text", "")[:500]
                    if src and txt:
                        all_source_chunks.append((src, txt))

        for query, pos_text in positive_pairs:
            pos_source = next(
                (s for s, t in all_source_chunks if t == pos_text), ""
            )
            neg = next(
                (t for s, t in all_source_chunks if s != pos_source and t != pos_text),
                None,
            )
            if neg:
                hard_negative_map[query] = neg

    # Write JSONL
    pairs_exported = 0
    csv_path = output_path.replace(".jsonl", ".csv")
    with open(output_path, "w", encoding="utf-8") as jf, \
         open(csv_path, "w", newline="", encoding="utf-8") as cf:

        writer = csv.writer(cf)
        writer.writerow(["query", "positive_passage", "negative_passage"])

        for query, pos_text in positive_pairs:
            neg_text = hard_negative_map.get(query)
            if not neg_text and negative_pairs:
                # Fallback: use a negative pair's chunk from a different query
                neg_text = next(
                    (t for q, t in negative_pairs if q != query), None
                )
            if not neg_text:
                continue

            row = {"query": query, "positive": pos_text, "negative": neg_text}
            jf.write(json.dumps(row) + "\n")
            writer.writerow([query, pos_text, neg_text])
            pairs_exported += 1

    return {
        "pairs_exported": pairs_exported,
        "positive_pairs": len(positive_pairs),
        "negative_pairs": len(negative_pairs),
        "output_path": output_path,
        "ready_for_training": pairs_exported >= 500,
    }


# ── Export format 2: Intent classifier training data ─────────────────────────

def export_intent_classifier_data(
    output_path: str = os.path.join(_OUTPUT_DIR, "intent_labels.csv"),
) -> dict:
    """Export labelled intent data for training a query intent classifier."""
    os.makedirs(_OUTPUT_DIR, exist_ok=True)
    events = load_all_events()

    rows: list[dict] = []
    intent_dist: dict[str, int] = {}

    for qr in events["query_responses"]:
        query = qr.get("query", "")
        if not query:
            continue

        tools = qr.get("tools_called", [])
        response = qr.get("response", "")

        intent = "general_question"
        confidence = 0.7

        # Unambiguous: tool was called
        for tool in tools:
            for tool_key, label in _TOOL_INTENT_MAP.items():
                if tool_key in tool:
                    intent = label
                    confidence = 1.0
                    break
            if confidence == 1.0:
                break

        # Infer from standards detected or response content
        if confidence < 1.0:
            detected = qr.get("detected_standards", [])
            if any("1668" in s for s in detected):
                intent = "ventilation_lookup"
            elif any("3500" in s for s in detected) or any("3500" in t for t in tools):
                intent = "hydraulic_lookup"
            elif "knowledge_base" in " ".join(tools):
                intent = "standards_lookup"
                confidence = 0.8

        rows.append({"query": query, "intent": intent, "confidence": confidence})
        intent_dist[intent] = intent_dist.get(intent, 0) + 1

    with open(output_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=["query", "intent", "confidence"])
        writer.writeheader()
        writer.writerows(rows)

    min_class_count = min(intent_dist.values()) if intent_dist else 0

    return {
        "examples_exported": len(rows),
        "intent_distribution": intent_dist,
        "output_path": output_path,
        "ready_for_training": min_class_count >= 50,
    }


# ── Export format 3: Correction pairs ────────────────────────────────────────

def export_correction_pairs(
    output_path: str = os.path.join(_OUTPUT_DIR, "corrections.jsonl"),
) -> dict:
    """Export correction data as DPO/RLHF preference pairs.

    Format:
      {"prompt": str, "chosen": str, "rejected": str}
    """
    os.makedirs(_OUTPUT_DIR, exist_ok=True)
    events = load_all_events()

    exported = 0
    with open(output_path, "w", encoding="utf-8") as f:
        for corr in events["corrections"]:
            prompt = corr.get("original_query", "")
            chosen = corr.get("correction_text", "")
            rejected = corr.get("original_response", "")
            if not (prompt and chosen and rejected):
                continue
            f.write(json.dumps({"prompt": prompt, "chosen": chosen, "rejected": rejected}) + "\n")
            exported += 1

    return {
        "pairs_exported": exported,
        "output_path": output_path,
        "ready_for_training": exported >= 50,
    }


# ── Master export ─────────────────────────────────────────────────────────────

def export_all_training_data(output_dir: str = _OUTPUT_DIR) -> dict:
    """Run all three export functions and print a readiness report."""
    print(f"\nMeridian Training Data Export")
    print("=" * 50)

    events = load_all_events()
    query_count = len(events["query_responses"])
    feedback_count = len(events["feedback"])
    correction_count = len(events["corrections"])

    emb_result = export_embedding_training_pairs(
        os.path.join(output_dir, "embedding_pairs.jsonl")
    )
    intent_result = export_intent_classifier_data(
        os.path.join(output_dir, "intent_labels.csv")
    )
    corr_result = export_correction_pairs(
        os.path.join(output_dir, "corrections.jsonl")
    )

    print("\nReadiness Report:")
    print("-" * 50)

    checks = [
        ("Embedding fine-tuning", emb_result["pairs_exported"], 500, feedback_count),
        ("Intent classifier",     intent_result["examples_exported"], 300, query_count),
        ("Correction fine-tuning", corr_result["pairs_exported"], 50, correction_count),
    ]

    for name, current, target, raw_count in checks:
        ready = current >= target
        pct = min(current / target * 100, 100) if target else 0
        status = "READY" if ready else f"need {target - current} more"
        print(f"  {name}: {current}/{target} ({pct:.0f}%) [{status}]")
        if not ready and raw_count > 0:
            rate_per_100 = current / max(raw_count, 1) * 100
            days_needed = max(0, int((target - current) / max(rate_per_100 / 30, 1)))
            if days_needed > 0:
                print(f"    → at current collection rate: ~{days_needed} more days")

    print("\nExported to:", output_dir)

    return {
        "embedding_pairs": emb_result,
        "intent_classifier": intent_result,
        "correction_pairs": corr_result,
    }
