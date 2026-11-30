-- Fresh Kubernetes database; application startup validates instead of changing DDL.
CREATE TABLE IF NOT EXISTS public."user" (
    id UUID PRIMARY KEY,
    username VARCHAR(255),
    display_name VARCHAR(255),
    first_name VARCHAR(255),
    last_name VARCHAR(255),
    phone VARCHAR(255) UNIQUE,
    email VARCHAR(255) NOT NULL UNIQUE,
    password VARCHAR(255) NOT NULL,
    role VARCHAR(255) NOT NULL CHECK (role IN ('PASSENGER', 'DRIVER', 'ADMIN')),
    status VARCHAR(255) NOT NULL CHECK (status IN ('ACTIVE', 'INACTIVE', 'BLOCKED')),
    created_at TIMESTAMPTZ,
    updated_at TIMESTAMPTZ,
    deleted_at TIMESTAMPTZ
);
CREATE TABLE IF NOT EXISTS refresh_session (
    token_hash VARCHAR(64) PRIMARY KEY,
    user_id UUID NOT NULL,
    family_id UUID NOT NULL,
    expires_at TIMESTAMPTZ NOT NULL,
    revoked_at TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS idx_refresh_family ON refresh_session(family_id);
