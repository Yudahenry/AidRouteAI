-- Who wrote the cluster summary. Status logic reads this instead of re-calling the LLM,
-- so SINGLE_SOURCE_READY survives unmerge/merge. Constant default: no table rewrite.
ALTER TABLE incident_clusters
    ADD COLUMN summary_source text NOT NULL DEFAULT 'fallback'
    CHECK (summary_source IN ('llm', 'fallback'));
