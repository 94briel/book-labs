CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS agreement_chunks (
    agreement text NOT NULL,
    version int NOT NULL,
    clause text NOT NULL,
    title text NOT NULL,
    label text NOT NULL,
    effective_from date NOT NULL,
    effective_to date,
    text text NOT NULL,
    sha256 text NOT NULL,
    embedding vector(768) NOT NULL,
    ingested_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (agreement, version, clause)
);
CREATE INDEX IF NOT EXISTS agreement_chunks_embedding ON agreement_chunks USING hnsw (embedding vector_cosine_ops);

CREATE TABLE IF NOT EXISTS compliance_runs (
    day date PRIMARY KEY,
    attempts int NOT NULL DEFAULT 1,
    status text NOT NULL,
    findings int,
    started_at timestamptz NOT NULL DEFAULT now(),
    finished_at timestamptz
);

CREATE TABLE IF NOT EXISTS findings (
    key text PRIMARY KEY,
    day date NOT NULL,
    finding jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);

GRANT SELECT, INSERT ON agreement_chunks, findings TO agents;
GRANT SELECT, INSERT, UPDATE ON compliance_runs TO agents;
