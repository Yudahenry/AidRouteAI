import re
from typing import Iterable, Optional, Set, Tuple

from sqlalchemy.orm import Session

from backend.app.config import get_settings
from backend.app.database import DispatchPlan, IncidentCluster, RawReport
from backend.app.schemas import GateResult

STOPWORDS: Set[str] = {
    "a", "an", "and", "are", "as", "at", "be", "been", "by", "for", "from",
    "has", "have", "in", "is", "it", "near", "need", "needed", "needs", "of",
    "on", "or", "people", "report", "reported", "sector", "the", "there", "to",
    "urgent", "we", "with",
}


def tokenize(text: str) -> Set[str]:
    tokens = set(re.findall(r"[a-z0-9]+", text.lower()))
    return {t for t in tokens if len(t) > 1 and t not in STOPWORDS}


def compute_token_similarity(text_a: str, text_b: str) -> float:
    tokens_a = tokenize(text_a)
    tokens_b = tokenize(text_b)
    if not tokens_a or not tokens_b:
        return 0.0
    intersection = len(tokens_a & tokens_b)
    union = len(tokens_a | tokens_b)
    return round(intersection / union, 4) if union else 0.0


def recalculate_cluster_stats(db: Session, session_id: str, cluster: IncidentCluster) -> None:
    """Recalculate min_people, max_people, and independent_source_count from member reports."""
    reports = (
        db.query(RawReport)
        .filter(RawReport.session_id == session_id, RawReport.cluster_id == cluster.id)
        .all()
    )
    if not reports:
        return

    mins = [r.extracted_min_people for r in reports if r.extracted_min_people > 0]
    maxs = [r.extracted_max_people for r in reports if r.extracted_max_people > 0]
    cluster.min_people = min(mins) if mins else 0
    cluster.max_people = max(maxs) if maxs else 0

    distinct_sources = {r.source.strip().lower() for r in reports if r.source}
    cluster.independent_source_count = max(1, len(distinct_sources))

    if cluster.independent_source_count >= 2:
        cluster.verification_status = "CORROBORATED"


def _find_best_candidate(
    db: Session,
    session_id: str,
    region: str,
    need_type: str,
    text: str,
    exclude_p0: bool,
) -> Tuple[Optional[IncidentCluster], float]:
    query = db.query(IncidentCluster).filter(
        IncidentCluster.session_id == session_id,
        IncidentCluster.region == region,
        IncidentCluster.need_type == need_type,
    )
    if exclude_p0:
        query = query.filter(IncidentCluster.urgency_level != "P0_CRITICAL")

    candidates = query.all()
    best_cluster: Optional[IncidentCluster] = None
    best_score = 0.0

    for candidate in candidates:
        cluster_reports = (
            db.query(RawReport)
            .filter(RawReport.session_id == session_id, RawReport.cluster_id == candidate.id)
            .all()
        )
        candidate_text = " ".join([candidate.title] + [r.text for r in cluster_reports])
        score = compute_token_similarity(text, candidate_text)
        if score >= best_score:
            best_score = score
            best_cluster = candidate

    return best_cluster, best_score


def deduplicate_and_assign_cluster(
    db: Session,
    session_id: str,
    report: RawReport,
    gate_result: GateResult,
    default_title: str,
) -> Tuple[IncidentCluster, bool]:
    """
    Victim-safe deduplication:
    - P0_CRITICAL reports NEVER auto-merge; they create a separate cluster and attach
      a suggested_merge_cluster_id + suggested_merge_reason if a similar cluster exists.
    - Non-P0 reports auto-merge when normalized (region, need_type) match and token
      similarity meets threshold, aggregating headcount as a min-max range.
    Returns (cluster, was_auto_merged).
    """
    settings = get_settings()

    if gate_result.urgency_level == "P0_CRITICAL":
        candidate, score = _find_best_candidate(
            db=db,
            session_id=session_id,
            region=gate_result.normalized_region,
            need_type=gate_result.normalized_need,
            text=report.text,
            exclude_p0=False,
        )
        suggested_id = None
        suggested_reason = None
        if candidate is not None and score >= settings.p0_suggestion_similarity_threshold:
            suggested_id = candidate.id
            suggested_reason = (
                f"Potential duplicate P0 incident with cluster #{candidate.id} "
                f"(region={gate_result.normalized_region}, need={gate_result.normalized_need}, "
                f"similarity={score:.2f}). Human approval required before merging."
            )

        cluster = IncidentCluster(
            session_id=session_id,
            title=default_title,
            region=gate_result.normalized_region,
            need_type=gate_result.normalized_need,
            urgency_level=gate_result.urgency_level,
            min_people=gate_result.min_people,
            max_people=gate_result.max_people,
            independent_source_count=1,
            verification_status="NEEDS_FIELD_CHECK" if gate_result.is_incomplete else "SINGLE_SOURCE_READY",
            suggested_merge_cluster_id=suggested_id,
            suggested_merge_reason=suggested_reason,
        )
        db.add(cluster)
        db.flush()

        report.cluster_id = cluster.id
        report.merge_status = "SEPARATE_P0"
        report.merge_reason = (
            "P0_CRITICAL safety rule: never auto-merged; created separate cluster."
        )
        return cluster, False

    # Non-P0 path: check for auto-merge candidate among non-P0 clusters
    candidate, score = _find_best_candidate(
        db=db,
        session_id=session_id,
        region=gate_result.normalized_region,
        need_type=gate_result.normalized_need,
        text=report.text,
        exclude_p0=True,
    )

    if (
        candidate is not None
        and gate_result.normalized_region != "Unknown"
        and score >= settings.dedup_similarity_threshold
    ):
        report.cluster_id = candidate.id
        report.merge_status = "AUTO_MERGED"
        report.merge_reason = (
            f"Auto-merged into cluster #{candidate.id}: same region ({gate_result.normalized_region}), "
            f"same need ({gate_result.normalized_need}), token similarity={score:.2f}."
        )

        # Range aggregation instead of summing
        if gate_result.has_headcount and gate_result.max_people > 0:
            if candidate.min_people > 0:
                candidate.min_people = min(candidate.min_people, gate_result.min_people)
            else:
                candidate.min_people = gate_result.min_people
            candidate.max_people = max(candidate.max_people, gate_result.max_people)

        db.flush()
        recalculate_cluster_stats(db, session_id, candidate)
        return candidate, True

    cluster = IncidentCluster(
        session_id=session_id,
        title=default_title,
        region=gate_result.normalized_region,
        need_type=gate_result.normalized_need,
        urgency_level=gate_result.urgency_level,
        min_people=gate_result.min_people,
        max_people=gate_result.max_people,
        independent_source_count=1,
        verification_status="NEEDS_FIELD_CHECK" if gate_result.is_incomplete else "SINGLE_SOURCE_READY",
    )
    db.add(cluster)
    db.flush()

    report.cluster_id = cluster.id
    report.merge_status = "SEPARATE"
    report.merge_reason = "No matching non-P0 cluster met similarity threshold."
    return cluster, False


def unmerge_report_to_new_cluster(
    db: Session,
    session_id: str,
    report_id: int,
) -> Tuple[RawReport, IncidentCluster, Optional[IncidentCluster]]:
    """
    Split a merged report out of its current cluster into a standalone cluster
    and recalculate headcount ranges on the original cluster.
    """
    report = (
        db.query(RawReport)
        .filter(RawReport.session_id == session_id, RawReport.id == report_id)
        .first()
    )
    if report is None:
        raise ValueError(f"Report {report_id} not found in session")

    old_cluster_id = report.cluster_id
    old_cluster: Optional[IncidentCluster] = None
    if old_cluster_id is not None:
        old_cluster = (
            db.query(IncidentCluster)
            .filter(IncidentCluster.session_id == session_id, IncidentCluster.id == old_cluster_id)
            .first()
        )

    sibling_count = 0
    if old_cluster_id is not None:
        sibling_count = (
            db.query(RawReport)
            .filter(RawReport.session_id == session_id, RawReport.cluster_id == old_cluster_id)
            .count()
        )
    if sibling_count <= 1:
        raise ValueError("Report is already in its own standalone cluster")

    new_cluster = IncidentCluster(
        session_id=session_id,
        title=f"{report.normalized_need.title()} Request - {report.normalized_region} (Unmerged)",
        region=report.normalized_region,
        need_type=report.normalized_need,
        urgency_level=report.urgency_level,
        min_people=report.extracted_min_people,
        max_people=report.extracted_max_people,
        independent_source_count=1,
        verification_status="SINGLE_SOURCE_READY",
    )
    db.add(new_cluster)
    db.flush()

    report.cluster_id = new_cluster.id
    report.merge_status = "UNMERGED"
    report.merge_reason = f"Unmerged from cluster #{old_cluster_id} by coordinator."
    db.flush()

    if old_cluster is not None:
        recalculate_cluster_stats(db, session_id, old_cluster)

    return report, new_cluster, old_cluster


def accept_cluster_merge(
    db: Session,
    session_id: str,
    cluster_id: int,
) -> IncidentCluster:
    """
    Explicitly accept a P0 suggested merge, moving reports into the target cluster,
    recalculating range stats, and removing the redundant source cluster.
    """
    source_cluster = (
        db.query(IncidentCluster)
        .filter(IncidentCluster.session_id == session_id, IncidentCluster.id == cluster_id)
        .first()
    )
    if source_cluster is None:
        raise ValueError(f"Cluster {cluster_id} not found in session")
    if source_cluster.suggested_merge_cluster_id is None:
        raise ValueError(f"Cluster {cluster_id} has no suggested merge target")

    target_cluster = (
        db.query(IncidentCluster)
        .filter(
            IncidentCluster.session_id == session_id,
            IncidentCluster.id == source_cluster.suggested_merge_cluster_id,
        )
        .first()
    )
    if target_cluster is None:
        raise ValueError("Suggested target cluster no longer exists")

    reports = (
        db.query(RawReport)
        .filter(RawReport.session_id == session_id, RawReport.cluster_id == source_cluster.id)
        .all()
    )
    for r in reports:
        r.cluster_id = target_cluster.id
        r.merge_status = "COORDINATOR_MERGED"
        r.merge_reason = (
            f"Coordinator accepted merge from cluster #{source_cluster.id} into #{target_cluster.id}."
        )

    # Remove pending unapproved dispatch plans for the absorbed cluster
    db.query(DispatchPlan).filter(
        DispatchPlan.session_id == session_id,
        DispatchPlan.cluster_id == source_cluster.id,
        DispatchPlan.decision_status == "PENDING_APPROVAL",
    ).delete()

    db.flush()
    recalculate_cluster_stats(db, session_id, target_cluster)
    db.delete(source_cluster)
    db.flush()

    return target_cluster
