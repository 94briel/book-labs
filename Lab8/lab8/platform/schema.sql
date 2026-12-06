CREATE SEQUENCE incident_numbers START 412;

CREATE TABLE incidents (
    id text PRIMARY KEY DEFAULT 'INC-' || lpad(nextval('incident_numbers')::text, 4, '0'),
    alert_key text UNIQUE NOT NULL,
    service text NOT NULL,
    release text,
    status text NOT NULL DEFAULT 'open',
    notifications int NOT NULL DEFAULT 1,
    opened_at timestamptz NOT NULL DEFAULT now(),
    closed_at timestamptz
);

CREATE TABLE runs (
    incident text PRIMARY KEY REFERENCES incidents,
    step text NOT NULL,
    state jsonb NOT NULL DEFAULT '{}',
    budget int NOT NULL,
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE actions (
    incident text NOT NULL REFERENCES incidents,
    environment text NOT NULL CHECK (environment IN ('staging', 'production')),
    action jsonb NOT NULL,
    evidence jsonb NOT NULL,
    status text NOT NULL,
    decided_by text,
    decided_at timestamptz,
    result jsonb,
    PRIMARY KEY (incident, environment)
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

CREATE FUNCTION refuse_change() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'the audit log is append-only';
END $$ LANGUAGE plpgsql;

CREATE TRIGGER audit_is_append_only BEFORE UPDATE OR DELETE ON audit
    FOR EACH ROW EXECUTE FUNCTION refuse_change();

CREATE TRIGGER audit_is_never_emptied BEFORE TRUNCATE ON audit
    FOR EACH STATEMENT EXECUTE FUNCTION refuse_change();

CREATE ROLE agents LOGIN PASSWORD 'agents';
GRANT SELECT, INSERT, UPDATE ON incidents, runs, actions TO agents;
GRANT SELECT ON kill_switch TO agents;
GRANT SELECT, INSERT ON audit TO agents;
GRANT USAGE ON SEQUENCE incident_numbers, audit_id_seq TO agents;

CREATE FUNCTION refuse_decision() RETURNS trigger AS $$
BEGIN
    IF NEW.status IN ('approved', 'rejected') AND current_user <> 'platform' THEN
        RAISE EXCEPTION 'only a person, through ops, decides on an action';
    END IF;
    RETURN NEW;
END $$ LANGUAGE plpgsql;

CREATE TRIGGER decisions_belong_to_people BEFORE INSERT OR UPDATE ON actions
    FOR EACH ROW EXECUTE FUNCTION refuse_decision();
