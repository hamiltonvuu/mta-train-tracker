-- One row per board configuration.
CREATE TABLE boards (
    id                   integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    key                  uuid NOT NULL UNIQUE DEFAULT gen_random_uuid(),
    name                 text NOT NULL CHECK (char_length(name) BETWEEN 1 AND 50),
    description          text NOT NULL DEFAULT '' CHECK (char_length(description) <= 200),
    search_query         jsonb NOT NULL,
    search_query_version smallint NOT NULL CHECK (search_query_version BETWEEN 0 AND 255),
    -- Goes up on every save; a write must name the version it is changing.
    version              integer NOT NULL DEFAULT 1,
    created_at           timestamptz NOT NULL DEFAULT now(),
    updated_at           timestamptz NOT NULL DEFAULT now()
);
