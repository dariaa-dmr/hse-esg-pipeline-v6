PRAGMA foreign_keys = ON;
PRAGMA journal_mode = WAL;

CREATE TABLE IF NOT EXISTS pipeline_runs (
    run_id TEXT PRIMARY KEY,
    parent_run_id TEXT NULL REFERENCES pipeline_runs(run_id),
    created_at TEXT NOT NULL,
    status TEXT NOT NULL,
    code_version TEXT NOT NULL,
    config_hash TEXT NOT NULL,
    notes TEXT NULL
);

CREATE TABLE IF NOT EXISTS stage_runs (
    stage_run_id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL REFERENCES pipeline_runs(run_id),
    stage_name TEXT NOT NULL,
    attempt INTEGER NOT NULL CHECK (attempt >= 1),
    status TEXT NOT NULL,
    started_at TEXT NULL,
    finished_at TEXT NULL,
    code_version TEXT NOT NULL,
    config_hash TEXT NOT NULL,
    policy_version TEXT NULL,
    error_summary TEXT NULL,
    UNIQUE(run_id, stage_name, attempt)
);

CREATE TABLE IF NOT EXISTS artifacts (
    artifact_id TEXT PRIMARY KEY,
    artifact_type TEXT NOT NULL,
    path TEXT NOT NULL UNIQUE,
    sha256 TEXT NOT NULL,
    size_bytes INTEGER NOT NULL CHECK(size_bytes >= 0),
    row_count INTEGER NULL CHECK(row_count IS NULL OR row_count >= 0),
    schema_name TEXT NULL,
    schema_version TEXT NULL,
    created_at TEXT NOT NULL,
    created_by_stage_run_id TEXT NULL REFERENCES stage_runs(stage_run_id)
);

CREATE TABLE IF NOT EXISTS stage_inputs (
    stage_run_id TEXT NOT NULL REFERENCES stage_runs(stage_run_id),
    artifact_id TEXT NOT NULL REFERENCES artifacts(artifact_id),
    input_role TEXT NOT NULL,
    PRIMARY KEY(stage_run_id, artifact_id, input_role)
);

CREATE TABLE IF NOT EXISTS stage_outputs (
    stage_run_id TEXT NOT NULL REFERENCES stage_runs(stage_run_id),
    artifact_id TEXT NOT NULL REFERENCES artifacts(artifact_id),
    output_role TEXT NOT NULL,
    PRIMARY KEY(stage_run_id, artifact_id, output_role)
);

CREATE TABLE IF NOT EXISTS quality_checks (
    check_id TEXT PRIMARY KEY,
    scope_type TEXT NOT NULL,
    scope_id TEXT NOT NULL,
    check_name TEXT NOT NULL,
    status TEXT NOT NULL,
    details_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS releases (
    release_id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL REFERENCES pipeline_runs(run_id),
    status TEXT NOT NULL,
    created_at TEXT NOT NULL,
    approved_at TEXT NULL,
    quality_gate_status TEXT NOT NULL,
    manifest_path TEXT NOT NULL,
    notes TEXT NULL
);

CREATE TABLE IF NOT EXISTS release_artifacts (
    release_id TEXT NOT NULL REFERENCES releases(release_id),
    artifact_id TEXT NOT NULL REFERENCES artifacts(artifact_id),
    role TEXT NOT NULL,
    PRIMARY KEY(release_id, artifact_id, role)
);

CREATE TABLE IF NOT EXISTS registry_state (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_stage_runs_run ON stage_runs(run_id, stage_name, attempt);
CREATE INDEX IF NOT EXISTS idx_artifacts_stage ON artifacts(created_by_stage_run_id);
CREATE INDEX IF NOT EXISTS idx_quality_scope ON quality_checks(scope_type, scope_id);
CREATE INDEX IF NOT EXISTS idx_releases_run ON releases(run_id, status);
