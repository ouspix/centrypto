CREATE TABLE IF NOT EXISTS observation (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    source text NOT NULL,
    symbol text NOT NULL,
    event_ms bigint NOT NULL,
    received_ms bigint NOT NULL,
    fingerprint bytea NOT NULL,
    payload bytea NOT NULL,
    exported_at timestamptz,
    UNIQUE (source, symbol, event_ms, fingerprint)
);
CREATE INDEX IF NOT EXISTS observation_available ON observation (source, symbol, received_ms);
CREATE INDEX IF NOT EXISTS observation_pending ON observation (id) WHERE exported_at IS NULL;
CREATE TABLE IF NOT EXISTS health (
    at bigint NOT NULL,
    source text NOT NULL,
    state text NOT NULL,
    PRIMARY KEY (at, source, state)
);
