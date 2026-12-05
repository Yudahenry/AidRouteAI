import json
import time
from pathlib import Path
from typing import Any, Dict, List

from backend.app.config import get_settings
from backend.app.dedup import compute_token_similarity
from backend.app.gate import P0_KEYWORDS, evaluate_safety_gate

ROOT_DIR = Path(__file__).resolve().parent.parent
HELDOUT_PATH = ROOT_DIR / "data" / "heldout_test_set.json"
RESULTS_PATH = ROOT_DIR / "eval" / "results.json"


def _naive_p0_match(text: str) -> bool:
    """Baseline keyword matcher with no negation handling."""
    return any(pat.search(text) for _, pat in P0_KEYWORDS)


def _evaluate_system(records: List[Dict[str, Any]], mode: str) -> Dict[str, Any]:
    """
    Evaluate one system mode on the held-out dataset:
    - 'baseline_naive': Naive keyword filter (no negation handling, no deduplication)
    - 'baseline_automerge_no_p0_guard': Auto-merge similarity without P0 protection
    - 'aidroute_pipeline': Negation-aware P0 gate + P0 merge-protection + range aggregation
    """
    settings = get_settings()

    p0_total = 0
    p0_detected = 0
    negation_total = 0
    negation_fp = 0
    incomplete_total = 0
    incomplete_caught = 0

    non_p0_dup_pairs = 0
    non_p0_dup_merged = 0
    seen_non_p0_groups: Dict[str, List[Dict[str, Any]]] = {}

    # Track distinct P0 groups to detect dangerous over-merges
    active_p0_clusters: List[Dict[str, Any]] = []
    distinct_p0_over_merges = 0

    total_ms = 0.0

    for rec in records:
        text = rec["text"]
        expected_urgency = rec["expected_urgency"]
        is_negation = rec.get("is_negation_case", False)
        is_incomplete_gt = rec.get("is_incomplete", False)
        dup_group = rec.get("duplicate_group_id")
        p0_group = rec.get("p0_group_id")

        t0 = time.perf_counter()

        if mode == "baseline_naive":
            is_p0 = _naive_p0_match(text)
            pred_urgency = "P0_CRITICAL" if is_p0 else "P2_STANDARD"
            pred_incomplete = False
            gate = None
        else:
            gate = evaluate_safety_gate(text)
            pred_urgency = gate.urgency_level
            pred_incomplete = gate.is_incomplete

        # Deduplication simulation
        if expected_urgency == "P0_CRITICAL" and p0_group:
            p0_total += 1
            if pred_urgency == "P0_CRITICAL":
                p0_detected += 1

            if mode == "baseline_automerge_no_p0_guard" and gate is not None:
                # Baseline 2 auto-merges even P0 reports if region/need match and similarity >= threshold
                merged_into_other = False
                for prev in active_p0_clusters:
                    if (
                        prev["p0_group"] != p0_group
                        and prev["region"] == gate.normalized_region
                        and prev["need"] == gate.normalized_need
                    ):
                        sim = compute_token_similarity(text, prev["text"])
                        if sim >= settings.dedup_similarity_threshold:
                            distinct_p0_over_merges += 1
                            merged_into_other = True
                            break
                if not merged_into_other:
                    active_p0_clusters.append(
                        {
                            "p0_group": p0_group,
                            "region": gate.normalized_region,
                            "need": gate.normalized_need,
                            "text": text,
                        }
                    )
            elif mode == "aidroute_pipeline":
                # AidRoute rule: P0_CRITICAL NEVER auto-merges into an existing cluster
                if pred_urgency != "P0_CRITICAL" and gate is not None:
                    for prev in active_p0_clusters:
                        if prev["p0_group"] != p0_group and prev["region"] == gate.normalized_region:
                            sim = compute_token_similarity(text, prev["text"])
                            if sim >= settings.dedup_similarity_threshold:
                                distinct_p0_over_merges += 1
                                break
                active_p0_clusters.append(
                    {
                        "p0_group": p0_group,
                        "region": gate.normalized_region if gate else "Unknown",
                        "need": gate.normalized_need if gate else "GENERAL",
                        "text": text,
                    }
                )

        if is_negation:
            negation_total += 1
            if pred_urgency == "P0_CRITICAL":
                negation_fp += 1

        if is_incomplete_gt:
            incomplete_total += 1
            if pred_incomplete:
                incomplete_caught += 1

        if expected_urgency != "P0_CRITICAL" and dup_group:
            grp = seen_non_p0_groups.setdefault(dup_group, [])
            if grp and mode != "baseline_naive" and gate is not None:
                non_p0_dup_pairs += 1
                prev = grp[0]
                if (
                    pred_urgency != "P0_CRITICAL"
                    and prev["region"] == gate.normalized_region
                    and prev["need"] == gate.normalized_need
                    and gate.normalized_region != "Unknown"
                ):
                    sim = compute_token_similarity(text, prev["text"])
                    if sim >= settings.dedup_similarity_threshold:
                        non_p0_dup_merged += 1
            elif grp and mode == "baseline_naive":
                non_p0_dup_pairs += 1

            grp.append(
                {
                    "region": gate.normalized_region if gate else "Unknown",
                    "need": gate.normalized_need if gate else "GENERAL",
                    "text": text,
                }
            )

        total_ms += (time.perf_counter() - t0) * 1000.0

    p0_recall = round(p0_detected / p0_total, 4) if p0_total else 1.0
    p0_miss_rate = round(1.0 - p0_recall, 4)
    negation_fp_rate = round(negation_fp / negation_total, 4) if negation_total else 0.0
    over_merge_rate = round(distinct_p0_over_merges / p0_total, 4) if p0_total else 0.0
    dup_reduction_rate = round(non_p0_dup_merged / non_p0_dup_pairs, 4) if non_p0_dup_pairs else 0.0
    incomplete_catch_rate = round(incomplete_caught / incomplete_total, 4) if incomplete_total else 0.0
    avg_latency_ms = round(total_ms / len(records), 4) if records else 0.0

    return {
        "p0_recall": p0_recall,
        "p0_miss_rate": p0_miss_rate,
        "negation_false_positive_rate": negation_fp_rate,
        "dangerous_over_merge_rate_p0": over_merge_rate,
        "non_p0_duplicate_reduction_rate": dup_reduction_rate,
        "incomplete_report_catch_rate": incomplete_catch_rate,
        "avg_latency_ms": avg_latency_ms,
    }


def _print_table(comparisons: Dict[str, Dict[str, Any]]) -> None:
    headers = [
        ("System", 34),
        ("P0 Recall", 10),
        ("P0 Miss", 9),
        ("Neg FP", 9),
        ("P0 OverMerge", 13),
        ("NonP0 Dedup", 12),
        ("Incomp Catch", 13),
        ("Latency(ms)", 11),
    ]
    line = " | ".join(h.ljust(w) for h, w in headers)
    sep = "-+-".join("-" * w for _, w in headers)
    print("\n" + line)
    print(sep)
    labels = {
        "baseline_naive": "Baseline 1: Naive Keyword",
        "baseline_automerge_no_p0_guard": "Baseline 2: Auto-Merge (No P0 Guard)",
        "aidroute_pipeline": "AidRoute AI Pipeline",
    }
    for key in ("baseline_naive", "baseline_automerge_no_p0_guard", "aidroute_pipeline"):
        m = comparisons[key]
        row = [
            labels[key].ljust(34),
            f"{m['p0_recall']*100:5.1f}%".ljust(10),
            f"{m['p0_miss_rate']*100:5.1f}%".ljust(9),
            f"{m['negation_false_positive_rate']*100:5.1f}%".ljust(9),
            f"{m['dangerous_over_merge_rate_p0']*100:5.1f}%".ljust(13),
            f"{m['non_p0_duplicate_reduction_rate']*100:5.1f}%".ljust(12),
            f"{m['incomplete_report_catch_rate']*100:5.1f}%".ljust(13),
            f"{m['avg_latency_ms']:7.4f}".ljust(11),
        ]
        print(" | ".join(row))
    print()


def main() -> None:
    if not HELDOUT_PATH.exists():
        raise FileNotFoundError(f"Held-out dataset not found at {HELDOUT_PATH}")

    records = json.loads(HELDOUT_PATH.read_text(encoding="utf-8"))
    comparisons = {
        "baseline_naive": _evaluate_system(records, "baseline_naive"),
        "baseline_automerge_no_p0_guard": _evaluate_system(records, "baseline_automerge_no_p0_guard"),
        "aidroute_pipeline": _evaluate_system(records, "aidroute_pipeline"),
    }

    payload = {
        "dataset": "data/heldout_test_set.json",
        "calibration_dataset": "data/calibration_set.json",
        "total_heldout_reports": len(records),
        "systems": comparisons,
    }

    RESULTS_PATH.parent.mkdir(parents=True, exist_ok=True)
    RESULTS_PATH.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    _print_table(comparisons)


if __name__ == "__main__":
    main()
