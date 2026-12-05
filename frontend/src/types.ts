export type Priority = "P0_CRITICAL" | "P1_HIGH" | "P2_STANDARD";
export type Verification = "CORROBORATED" | "SINGLE_SOURCE_READY" | "NEEDS_FIELD_CHECK" | "UNVERIFIED_DRAFT";
export type Terrain = "river" | "lowland" | "hill" | "coast";

/** Synthetic gazetteer position (meters on a 1000 x 1000 grid, origin at the center). */
export type MapLocation = {
  key: string;
  name: string;
  x: number;
  z: number;
  elevation: number;
  terrain: Terrain;
};

export interface Report {
  id: string;
  text: string;
  source: string;
  priority: Priority;
  negation_hits: string[];
  merge_reason: string | null;
  is_incomplete: boolean;
  created_at: string;
}

export interface Cluster {
  id: string;
  priority: Priority;
  location_key: string | null;
  location: MapLocation | null;
  need_categories: string[];
  min_people: number | null;
  max_people: number | null;
  verification_status: Verification;
  clarification_questions: string[];
  summary: string | null;
  summary_source: "llm" | "fallback";
  suggested_merge_cluster_id: string | null;
  suggested_merge_reason: string | null;
  reports: Report[];
  created_at: string;
}

export interface Plan {
  id: string;
  cluster_id: string;
  post_id: string;
  post_name: string;
  item: string;
  quantity: number;
  rationale: string;
  assumptions: string[];
  planner_mode: "agent" | "rule";
  status: "DRAFT" | "APPROVED" | "REJECTED";
}

export interface Post {
  id: string;
  name: string;
  location_key: string;
  location: MapLocation | null;
  item: string;
  quantity: number;
}

export interface Trace {
  id: string;
  stage: string;
  model: string | null;
  tool_name: string | null;
  latency_ms: number;
  error: string | null;
  output: Record<string, unknown>;
  created_at: string;
}

export interface State {
  clusters: Cluster[];
  plans: Plan[];
  posts: Post[];
  traces: Trace[];
  outage: boolean;
}

export interface Health {
  status: string;
  db: string;
  llm_mode: "live" | "outage";
}
