CREATE EXTENSION IF NOT EXISTS vector;

CREATE SEQUENCE incident_numbers START 412;

CREATE TABLE incidents (
    id text PRIMARY KEY DEFAULT 'INC-' || lpad(nextval('incident_numbers')::text, 4, '0'),
    alert_key text UNIQUE NOT NULL,
    service text NOT NULL,
    status text NOT NULL DEFAULT 'open',
    opened_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE actions (
    incident text PRIMARY KEY REFERENCES incidents,
    action jsonb NOT NULL,
    evidence jsonb NOT NULL,
    status text NOT NULL DEFAULT 'proposed',
    staging jsonb,
    decided_by text,
    decided_at timestamptz,
    result jsonb
);

CREATE TABLE kill_switch (
    id int PRIMARY KEY CHECK (id = 1),
    engaged boolean NOT NULL,
    changed_by text NOT NULL,
    changed_at timestamptz NOT NULL DEFAULT now()
);
INSERT INTO kill_switch (id, engaged, changed_by) VALUES (1, false, 'schema.sql');

CREATE TABLE audit (
    id bigserial PRIMARY KEY,
    at timestamptz NOT NULL DEFAULT now(),
    incident text,
    actor text NOT NULL,
    span text NOT NULL,
    name text NOT NULL,
    detail jsonb NOT NULL DEFAULT '{}'
);

CREATE TABLE agreement_chunks (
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
CREATE INDEX agreement_chunks_embedding ON agreement_chunks USING hnsw (embedding vector_cosine_ops);

CREATE TABLE findings (key text PRIMARY KEY, finding jsonb NOT NULL);

CREATE ROLE agents LOGIN PASSWORD 'agents';
GRANT SELECT, INSERT ON incidents, audit, agreement_chunks, findings TO agents;
GRANT SELECT, INSERT (incident, action, evidence), UPDATE (status, staging, result) ON actions TO agents;
GRANT UPDATE (status) ON incidents TO agents;
GRANT SELECT ON kill_switch TO agents;
GRANT USAGE ON SEQUENCE incident_numbers, audit_id_seq TO agents;

CREATE FUNCTION refuse_decision() RETURNS trigger AS $$
BEGIN
    IF NEW.status IN ('approved', 'rejected') AND current_user <> 'platform' THEN
        RAISE EXCEPTION 'only a person, through ops, decides on an action';
    END IF;
    RETURN NEW;
END $$ LANGUAGE plpgsql;

CREATE TRIGGER decisions_belong_to_people BEFORE UPDATE ON actions
    FOR EACH ROW EXECUTE FUNCTION refuse_decision();
