"""Evaluate the deterministic pipeline (F1 gate + F2 dedup + evidence status), LLM off.

    python eval/run_eval.py                       # held-out set -> eval/results.json
    python eval/run_eval.py --dataset data/calibration_set.json --sweep   # tune threshold

Threshold sweeps are refused on the held-out set: it is frozen and never used for tuning.
All data is synthetic, created and labeled by the AidRoute team.
"""
import argparse
import json
import subprocess
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.pipeline import dedup, gate  # noqa: E402
from app.pipeline.verify import evidence_status  # noqa: E402

HELDOUT = ROOT / "data" / "heldout_test_set.json"
DEFAULT_THRESHOLD = 0.35  # chosen from the calibration sweep


def run_pipeline(reports: list[dict], threshold: float) -> dict[str, dict]:
    """Feed reports in order through gate + dedup, keeping clusters in memory like the DB does."""
    clusters: dict[uuid.UUID, dict] = {}
    out = {}
    for r in reports:
        g = gate.classify(r["text"])
        cands = [dedup.Candidate(cid, c["agg"].priority, c["location_key"], c["agg"].need_categories, c["texts"])
                 for cid, c in clusters.items()]
        d = dedup.decide(g, r["text"], cands, threshold)
        row = {"priority": g.priority, "source": r["source"], "people_min": g.people_min,
               "people_max": g.people_max, "need_categories": g.need_categories}
        if d.action == "attach":
            cid = d.cluster_id
        else:
            cid = uuid.uuid4()
            clusters[cid] = {"location_key": g.location_key, "texts": [], "rows": [], "members": [],
                             "suggested": d.cluster_id if d.action == "new_with_suggestion" else None}
        c = clusters[cid]
        c["texts"].append(r["text"])
        c["rows"].append(row)
        c["members"].append(r["id"])
        c["agg"] = dedup.aggregate(c["rows"])
        out[r["id"]] = {"gate": g, "cluster": cid, "action": d.action}
    for res in out.values():
        c = clusters[res["cluster"]]
        res["status"] = evidence_status(c["agg"].distinct_sources, c["location_key"] is not None,
                                        bool(c["agg"].need_categories), llm_ok=False)
        res["cluster_members"] = c["members"]
    return out


def ratio(num: int, den: int) -> float | None:
    return round(num / den, 4) if den else None


def metrics(reports: list[dict], out: dict) -> dict:
    by_id = {r["id"]: r for r in reports}
    exp_p0 = [r for r in reports if r["expected_priority"] == "P0_CRITICAL"]
    p0_hit = sum(out[r["id"]]["gate"].priority == "P0_CRITICAL" for r in exp_p0)
    traps = [r for r in reports if r["is_negation_trap"]]
    trap_fp = [r["id"] for r in traps if out[r["id"]]["gate"].priority == "P0_CRITICAL"]
    over_merged = [r["id"] for r in exp_p0
                   if any(by_id[m]["group_id"] != r["group_id"] for m in out[r["id"]]["cluster_members"])]

    groups: dict[str, list[dict]] = {}
    for r in reports:
        if r["expected_priority"] != "P0_CRITICAL":
            groups.setdefault(r["group_id"], []).append(r)
    dup_groups = {g: rs for g, rs in groups.items() if len(rs) > 1}
    reducible = sum(len(rs) - 1 for rs in dup_groups.values())
    reduced = sum(len(rs) - len({out[r["id"]]["cluster"] for r in rs}) for rs in dup_groups.values())
    non_p0 = [r for r in reports if r["expected_priority"] != "P0_CRITICAL"]
    false_merged = [r["id"] for r in non_p0
                    if any(by_id[m]["group_id"] != r["group_id"] for m in out[r["id"]]["cluster_members"])]

    incomplete = [r for r in reports if r["is_incomplete"]]
    caught = sum(out[r["id"]]["gate"].is_incomplete for r in incomplete)
    flagged_complete = [r["id"] for r in reports if not r["is_incomplete"] and out[r["id"]]["gate"].is_incomplete]

    labels = ["P0_CRITICAL", "P1_HIGH", "P2_STANDARD"]
    confusion = {e: {p: 0 for p in labels} for e in labels}
    for r in reports:
        confusion[r["expected_priority"]][out[r["id"]]["gate"].priority] += 1

    return {
        "p0_recall": ratio(p0_hit, len(exp_p0)),
        "p0_miss_rate": ratio(len(exp_p0) - p0_hit, len(exp_p0)),
        "p0_missed_ids": [r["id"] for r in exp_p0 if out[r["id"]]["gate"].priority != "P0_CRITICAL"],
        "negation_false_positive_rate": ratio(len(trap_fp), len(traps)),
        "negation_false_positive_ids": trap_fp,
        "dangerous_p0_over_merge_rate": ratio(len(over_merged), len(exp_p0)),
        "non_p0_duplicate_reduction_rate": ratio(reduced, reducible),
        "non_p0_false_merge_rate": ratio(len(false_merged), len(non_p0)),
        "non_p0_false_merge_ids": false_merged,
        "incomplete_report_catch_rate": ratio(caught, len(incomplete)),
        "complete_reports_flagged_incomplete_ids": flagged_complete,
        "priority_accuracy": ratio(sum(confusion[l][l] for l in labels), len(reports)),
        "priority_confusion_expected_vs_predicted": confusion,
        "counts": {"reports": len(reports), "expected_p0": len(exp_p0), "negation_traps": len(traps),
                   "non_p0_duplicate_groups": len(dup_groups), "incomplete": len(incomplete)},
    }


def git_commit() -> str | None:
    try:
        return subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    except Exception:
        return None


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dataset", default=str(HELDOUT))
    ap.add_argument("--threshold", type=float, default=DEFAULT_THRESHOLD)
    ap.add_argument("--sweep", action="store_true", help="threshold sweep (calibration set only)")
    ap.add_argument("--out", default=None)
    args = ap.parse_args()
    path = Path(args.dataset).resolve()
    reports = json.loads(path.read_text(encoding="utf-8"))["reports"]

    if args.sweep:
        if path == HELDOUT.resolve():
            sys.exit("Refusing to sweep on the frozen held-out set. Tune on data/calibration_set.json.")
        print("threshold  dup_reduction  non_p0_false_merge  p0_over_merge")
        for t in [x / 100 for x in range(20, 80, 5)]:
            m = metrics(reports, run_pipeline(reports, t))
            print(f"{t:9.2f}  {m['non_p0_duplicate_reduction_rate']!s:>13}  {m['non_p0_false_merge_rate']!s:>18}"
                  f"  {m['dangerous_p0_over_merge_rate']!s:>13}")
        return

    result = {
        "data": "synthetic, team-labeled",
        "dataset": str(path.relative_to(ROOT)).replace("\\", "/"),
        "dataset_size": len(reports),
        "pipeline": "F1 gate + F2 dedup + evidence status, deterministic, LLM off",
        "dedup_threshold": args.threshold,
        "git_commit": git_commit(),
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "metrics": metrics(reports, run_pipeline(reports, args.threshold)),
    }
    text = json.dumps(result, indent=2)
    print(text)
    if args.out:
        Path(args.out).write_text(text + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
