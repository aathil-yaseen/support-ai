"""Foundation: identity, organizations, memberships, invitations, audit log, row-level security.

Revision ID: 0001
Revises:
Create Date: 2026-12-17
"""

from collections.abc import Sequence

from alembic import op

from supportai.core.config import get_settings

revision: str = "0001"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _statements(script: str) -> list[str]:
    """Split a SQL script on semicolons that are outside $$-quoted bodies.

    asyncpg runs one statement per call (prepared statements), so scripts are split here.
    """
    parts, current, in_dollar = [], [], False
    i = 0
    while i < len(script):
        if script.startswith("$$", i):
            in_dollar = not in_dollar
            current.append("$$")
            i += 2
            continue
        ch = script[i]
        if ch == ";" and not in_dollar:
            stmt = "".join(current).strip()
            if stmt:
                parts.append(stmt)
            current = []
        else:
            current.append(ch)
        i += 1
    tail = "".join(current).strip()
    if tail:
        parts.append(tail)
    return parts


def _run(script: str) -> None:
    for stmt in _statements(script):
        op.execute(stmt)


def upgrade() -> None:
    app_role = get_settings().app_db_role

    _run("CREATE EXTENSION IF NOT EXISTS citext")

    # Helpers used by RLS policies. An unset setting becomes NULL, which matches no rows.
    _run(
        """
        CREATE FUNCTION app_org_id() RETURNS uuid LANGUAGE sql STABLE AS
        $$ SELECT NULLIF(current_setting('app.org_id', true), '')::uuid $$;
        CREATE FUNCTION app_user_id() RETURNS uuid LANGUAGE sql STABLE AS
        $$ SELECT NULLIF(current_setting('app.user_id', true), '')::uuid $$;
        """
    )

    _run(
        """
        CREATE TYPE staff_role AS ENUM ('OWNER', 'ADMIN', 'AGENT');
        CREATE TYPE membership_status AS ENUM ('ACTIVE', 'DISABLED');
        CREATE TYPE availability AS ENUM ('ONLINE', 'AWAY', 'OFFLINE');
        CREATE TYPE principal_type AS ENUM ('STAFF', 'CUSTOMER');
        CREATE TYPE auth_token_purpose AS ENUM ('PASSWORD_RESET', 'EMAIL_VERIFY');
        """
    )

    _run(
        """
        CREATE TABLE users (
            id uuid PRIMARY KEY DEFAULT uuidv7(),
            email citext NOT NULL,
            password_hash text NOT NULL,
            name varchar(100) NOT NULL,
            avatar_url text,
            email_verified_at timestamptz,
            is_active boolean NOT NULL DEFAULT true,
            last_login_at timestamptz,
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT uq_users_email UNIQUE (email)
        );

        CREATE TABLE organizations (
            id uuid PRIMARY KEY DEFAULT uuidv7(),
            name varchar(100) NOT NULL,
            slug citext NOT NULL,
            widget_public_key varchar(64) NOT NULL,
            widget_allowed_origins text[] NOT NULL DEFAULT '{}',
            settings jsonb NOT NULL DEFAULT '{}',
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT uq_organizations_slug UNIQUE (slug),
            CONSTRAINT uq_organizations_widget_public_key UNIQUE (widget_public_key)
        );

        CREATE TABLE memberships (
            id uuid PRIMARY KEY DEFAULT uuidv7(),
            org_id uuid NOT NULL
                CONSTRAINT fk_memberships_org_id_organizations
                REFERENCES organizations (id) ON DELETE CASCADE,
            user_id uuid NOT NULL
                CONSTRAINT fk_memberships_user_id_users REFERENCES users (id) ON DELETE CASCADE,
            role staff_role NOT NULL,
            status membership_status NOT NULL DEFAULT 'ACTIVE',
            availability availability NOT NULL DEFAULT 'OFFLINE',
            max_open_tickets integer NOT NULL DEFAULT 25,
            skills text[] NOT NULL DEFAULT '{}',
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT uq_memberships_org_id UNIQUE (org_id, user_id)
        );
        CREATE INDEX ix_memberships_org_id ON memberships (org_id);
        CREATE INDEX ix_memberships_user_id ON memberships (user_id);

        CREATE TABLE invitations (
            id uuid PRIMARY KEY DEFAULT uuidv7(),
            org_id uuid NOT NULL
                CONSTRAINT fk_invitations_org_id_organizations
                REFERENCES organizations (id) ON DELETE CASCADE,
            email citext NOT NULL,
            role staff_role NOT NULL,
            token_hash varchar(64) NOT NULL,
            invited_by uuid
                CONSTRAINT fk_invitations_invited_by_memberships
                REFERENCES memberships (id) ON DELETE SET NULL,
            expires_at timestamptz NOT NULL,
            accepted_at timestamptz,
            revoked_at timestamptz,
            created_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT uq_invitations_token_hash UNIQUE (token_hash)
        );
        CREATE INDEX ix_invitations_org_id ON invitations (org_id);
        CREATE UNIQUE INDEX uq_invitations_pending_email ON invitations (org_id, email)
            WHERE accepted_at IS NULL AND revoked_at IS NULL;

        CREATE TABLE refresh_tokens (
            id uuid PRIMARY KEY DEFAULT uuidv7(),
            user_id uuid NOT NULL
                CONSTRAINT fk_refresh_tokens_user_id_users REFERENCES users (id) ON DELETE CASCADE,
            org_id uuid NOT NULL
                CONSTRAINT fk_refresh_tokens_org_id_organizations
                REFERENCES organizations (id) ON DELETE CASCADE,
            principal principal_type NOT NULL,
            family_id uuid NOT NULL,
            token_hash varchar(64) NOT NULL,
            expires_at timestamptz NOT NULL,
            revoked_at timestamptz,
            replaced_by uuid,
            user_agent varchar(300),
            ip varchar(64),
            created_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT uq_refresh_tokens_token_hash UNIQUE (token_hash)
        );
        CREATE INDEX ix_refresh_tokens_family ON refresh_tokens (family_id);

        CREATE TABLE auth_tokens (
            id uuid PRIMARY KEY DEFAULT uuidv7(),
            user_id uuid NOT NULL
                CONSTRAINT fk_auth_tokens_user_id_users REFERENCES users (id) ON DELETE CASCADE,
            purpose auth_token_purpose NOT NULL,
            token_hash varchar(64) NOT NULL,
            expires_at timestamptz NOT NULL,
            used_at timestamptz,
            created_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT uq_auth_tokens_token_hash UNIQUE (token_hash)
        );
        CREATE INDEX ix_auth_tokens_user_id ON auth_tokens (user_id);

        CREATE TABLE audit_logs (
            id uuid PRIMARY KEY DEFAULT uuidv7(),
            org_id uuid,
            actor_user_id uuid,
            action varchar(80) NOT NULL,
            target_type varchar(40),
            target_id uuid,
            ip varchar(64),
            user_agent varchar(300),
            data jsonb NOT NULL DEFAULT '{}',
            created_at timestamptz NOT NULL DEFAULT now()
        );
        CREATE INDEX ix_audit_logs_org_created ON audit_logs (org_id, created_at);
        """
    )

    # --- Row-level security ------------------------------------------------------------------
    _run(
        """
        ALTER TABLE organizations ENABLE ROW LEVEL SECURITY;
        CREATE POLICY org_member_read ON organizations FOR SELECT USING (
            id = app_org_id()
            OR EXISTS (SELECT 1 FROM memberships m
                       WHERE m.org_id = organizations.id AND m.user_id = app_user_id())
        );
        CREATE POLICY org_write ON organizations FOR INSERT WITH CHECK (id = app_org_id());
        CREATE POLICY org_update ON organizations FOR UPDATE
            USING (id = app_org_id()) WITH CHECK (id = app_org_id());

        ALTER TABLE memberships ENABLE ROW LEVEL SECURITY;
        CREATE POLICY membership_read ON memberships FOR SELECT
            USING (org_id = app_org_id() OR user_id = app_user_id());
        CREATE POLICY membership_insert ON memberships FOR INSERT
            WITH CHECK (org_id = app_org_id());
        CREATE POLICY membership_update ON memberships FOR UPDATE
            USING (org_id = app_org_id()) WITH CHECK (org_id = app_org_id());
        CREATE POLICY membership_delete ON memberships FOR DELETE USING (org_id = app_org_id());

        ALTER TABLE invitations ENABLE ROW LEVEL SECURITY;
        CREATE POLICY tenant_isolation ON invitations
            USING (org_id = app_org_id()) WITH CHECK (org_id = app_org_id());

        ALTER TABLE audit_logs ENABLE ROW LEVEL SECURITY;
        CREATE POLICY audit_read ON audit_logs FOR SELECT USING (org_id = app_org_id());
        CREATE POLICY audit_insert ON audit_logs FOR INSERT
            WITH CHECK (org_id IS NULL OR org_id = app_org_id());
        """
    )

    # Pre-auth lookup of an invitation's organization by token hash, without disabling RLS.
    _run(
        """
        CREATE FUNCTION invitation_org_id(p_token_hash text) RETURNS uuid
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS
        $$ SELECT org_id FROM invitations WHERE token_hash = p_token_hash $$;
        REVOKE ALL ON FUNCTION invitation_org_id(text) FROM PUBLIC;
        """
    )

    # --- Grants for the application role -------------------------------------------------------
    _run(
        f"""
        GRANT USAGE ON SCHEMA public TO {app_role};
        GRANT SELECT, INSERT, UPDATE, DELETE ON
            users, organizations, memberships, invitations, refresh_tokens, auth_tokens
            TO {app_role};
        GRANT SELECT, INSERT ON audit_logs TO {app_role};
        GRANT EXECUTE ON FUNCTION app_org_id(), app_user_id(), invitation_org_id(text)
            TO {app_role};
        """
    )


def downgrade() -> None:
    _run(
        """
        DROP FUNCTION IF EXISTS invitation_org_id(text);
        DROP TABLE IF EXISTS audit_logs, auth_tokens, refresh_tokens, invitations, memberships,
            organizations, users CASCADE;
        DROP TYPE IF EXISTS auth_token_purpose, principal_type, availability, membership_status,
            staff_role;
        DROP FUNCTION IF EXISTS app_user_id(), app_org_id();
        """
    )
