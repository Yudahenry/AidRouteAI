-- AidRoute AI initial schema.
-- Every row is scoped by session_id (demo isolation, no user accounts).
-- Invariants live here so the application cannot violate them by accident.

CREATE TABLE incident_clusters (
    id                         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    session_id                 uuid NOT NULL,
    priority                   text NOT NULL CHECK (priority IN ('P0_CRITICAL', 'P1_HIGH', 'P2_STANDARD')),
    location_key               text,          -- NULL = location unknown (incomplete report)
    need_categories            text[] NOT NULL DEFAULT '{}',
    min_people                 integer CHECK (min_people >= 0),
    max_people                 integer CHECK (max_people >= 0),
    verification_status        text NOT NULL DEFAULT 'UNVERIFIED_DRAFT'
        CHECK (verification_status IN ('CORROBORATED', 'SINGLE_SOURCE_READY', 'NEEDS_FIELD_CHECK', 'UNVERIFIED_DRAFT')),
    clarification_questions    jsonb NOT NULL DEFAULT '[]',
    summary                    text,
    suggested_merge_cluster_id uuid REFERENCES incident_clusters(id) ON DELETE SET NULL,
    suggested_merge_reason     text,
    merged_into_id             uuid REFERENCES incident_clusters(id) ON DELETE SET NULL,
    created_at                 timestamptz NOT NULL DEFAULT now(),
    -- people counts are a range, never a sum; both unknown or both known
    CONSTRAINT people_range_valid CHECK (
        (min_people IS NULL AND max_people IS NULL)
        OR (min_people IS NOT NULL AND max_people IS NOT NULL AND min_people <= max_people)
    ),
    CONSTRAINT merge_suggestion_has_reason CHECK (
        (suggested_merge_cluster_id IS NULL) = (suggested_merge_reason IS NULL)
    ),
    CONSTRAINT no_self_merge CHECK (merged_into_id IS DISTINCT FROM id AND suggested_merge_cluster_id IS DISTINCT FROM id)
);
CREATE INDEX incident_clusters_session_priority_idx ON incident_clusters (session_id, priority);
CREATE INDEX incident_clusters_dedup_idx ON incident_clusters (session_id, location_key, created_at DESC) WHERE merged_into_id IS NULL;
CREATE INDEX incident_clusters_suggested_merge_idx ON incident_clusters (suggested_merge_cluster_id) WHERE suggested_merge_cluster_id IS NOT NULL;
CREATE INDEX incident_clusters_merged_into_idx ON incident_clusters (merged_into_id) WHERE merged_into_id IS NOT NULL;

CREATE TABLE raw_reports (
    id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    session_id    uuid NOT NULL,
    text          text NOT NULL CHECK (char_length(text) BETWEEN 1 AND 2000),
    source        text NOT NULL CHECK (char_length(source) BETWEEN 1 AND 120),
    priority      text NOT NULL CHECK (priority IN ('P0_CRITICAL', 'P1_HIGH', 'P2_STANDARD')),
    negation_hits jsonb NOT NULL DEFAULT '[]',
    normalized    jsonb NOT NULL DEFAULT '{}',
    cluster_id    uuid REFERENCES incident_clusters(id) ON DELETE RESTRICT,
    merge_reason  text,
    is_incomplete boolean NOT NULL DEFAULT false,
    created_at    timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX raw_reports_session_cluster_idx ON raw_reports (session_id, cluster_id);
CREATE INDEX raw_reports_cluster_idx ON raw_reports (cluster_id);

CREATE TABLE relief_posts (
    id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    session_id   uuid NOT NULL,
    name         text NOT NULL,
    location_key text NOT NULL,
    item         text NOT NULL,
    quantity     integer NOT NULL CHECK (quantity >= 0),
    version      integer NOT NULL DEFAULT 0 CHECK (version >= 0),
    created_at   timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT relief_posts_one_row_per_post_item UNIQUE (session_id, name, item)
);
CREATE INDEX relief_posts_session_item_idx ON relief_posts (session_id, item);

CREATE TABLE dispatch_plans (
    id                uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    session_id        uuid NOT NULL,
    cluster_id        uuid NOT NULL REFERENCES incident_clusters(id) ON DELETE RESTRICT,
    post_id           uuid NOT NULL REFERENCES relief_posts(id) ON DELETE RESTRICT,
    item              text NOT NULL,
    quantity          integer NOT NULL CHECK (quantity > 0),
    rationale         text NOT NULL,
    assumptions       jsonb NOT NULL DEFAULT '[]',
    planner_mode      text NOT NULL CHECK (planner_mode IN ('agent', 'rule')),
    status            text NOT NULL DEFAULT 'DRAFT' CHECK (status IN ('DRAFT', 'APPROVED', 'REJECTED')),
    idempotency_key   text,
    approved_at       timestamptz,
    response_snapshot jsonb,
    created_at        timestamptz NOT NULL DEFAULT now(),
    -- an approved plan always carries its key, timestamp and stored response
    CONSTRAINT approved_plan_complete CHECK (
        status <> 'APPROVED'
        OR (idempotency_key IS NOT NULL AND approved_at IS NOT NULL AND response_snapshot IS NOT NULL)
    )
);
CREATE UNIQUE INDEX dispatch_plans_idempotency_key_uq
    ON dispatch_plans (session_id, idempotency_key) WHERE idempotency_key IS NOT NULL;
CREATE INDEX dispatch_plans_session_cluster_idx ON dispatch_plans (session_id, cluster_id);
CREATE INDEX dispatch_plans_cluster_idx ON dispatch_plans (cluster_id);
CREATE INDEX dispatch_plans_post_idx ON dispatch_plans (post_id);

-- Forward-only status: DRAFT -> APPROVED | REJECTED. Enforced in the DB, not just the route.
CREATE FUNCTION dispatch_plans_forward_only() RETURNS trigger AS $$
BEGIN
    IF OLD.status <> 'DRAFT' AND NEW.status IS DISTINCT FROM OLD.status THEN
        RAISE EXCEPTION 'plan % already %, cannot become %', OLD.id, OLD.status, NEW.status
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER dispatch_plans_forward_only_trg
    BEFORE UPDATE OF status ON dispatch_plans
    FOR EACH ROW EXECUTE FUNCTION dispatch_plans_forward_only();

CREATE TABLE agent_traces (
    id         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    session_id uuid NOT NULL,
    report_id  uuid REFERENCES raw_reports(id) ON DELETE CASCADE,
    cluster_id uuid REFERENCES incident_clusters(id) ON DELETE CASCADE,
    stage      text NOT NULL CHECK (stage IN ('gate', 'dedup', 'verify', 'planner', 'guardrail', 'approve')),
    model      text,
    tool_name  text,
    input      jsonb NOT NULL DEFAULT '{}',
    output     jsonb NOT NULL DEFAULT '{}',
    latency_ms integer NOT NULL DEFAULT 0 CHECK (latency_ms >= 0),
    error      text,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX agent_traces_session_created_idx ON agent_traces (session_id, created_at DESC);
CREATE INDEX agent_traces_report_idx ON agent_traces (report_id) WHERE report_id IS NOT NULL;
CREATE INDEX agent_traces_cluster_idx ON agent_traces (cluster_id) WHERE cluster_id IS NOT NULL;
