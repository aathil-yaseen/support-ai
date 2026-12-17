"""SLA policies and timers, CSAT ratings, portal and SLA-job lookups.

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-19
"""

from collections.abc import Sequence

from supportai.core.config import get_settings
from supportai.core.sqlscript import run_script

revision: str = "0003"
down_revision: str | Sequence[str] | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ACTIVE = "('OPEN', 'IN_PROGRESS', 'WAITING_FOR_CUSTOMER')"


def upgrade() -> None:
    app_role = get_settings().app_db_role

    run_script(
        f"""
        ALTER TABLE tickets
            ADD COLUMN first_response_due_at timestamptz,
            ADD COLUMN resolution_due_at timestamptz,
            ADD COLUMN first_response_breached_at timestamptz,
            ADD COLUMN resolution_breached_at timestamptz,
            ADD COLUMN sla_paused_at timestamptz,
            ADD COLUMN sla_paused_minutes integer NOT NULL DEFAULT 0;
        CREATE INDEX ix_tickets_sla_first_response ON tickets (first_response_due_at)
            WHERE status IN {ACTIVE} AND first_responded_at IS NULL;
        CREATE INDEX ix_tickets_sla_resolution ON tickets (resolution_due_at)
            WHERE status IN {ACTIVE};
        CREATE INDEX ix_tickets_resolved_at ON tickets (resolved_at) WHERE status = 'RESOLVED';

        CREATE TABLE sla_policies (
            id uuid PRIMARY KEY DEFAULT uuidv7(),
            org_id uuid NOT NULL
                CONSTRAINT fk_sla_policies_org_id_organizations
                REFERENCES organizations (id) ON DELETE CASCADE,
            priority ticket_priority NOT NULL,
            first_response_minutes integer NOT NULL,
            resolution_minutes integer NOT NULL,
            business_hours_only boolean NOT NULL DEFAULT false,
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT uq_sla_policies_org_priority UNIQUE (org_id, priority),
            CONSTRAINT ck_sla_policies_positive
                CHECK (first_response_minutes > 0 AND resolution_minutes > 0)
        );

        CREATE TABLE csat_ratings (
            id uuid PRIMARY KEY DEFAULT uuidv7(),
            org_id uuid NOT NULL
                CONSTRAINT fk_csat_ratings_org_id_organizations
                REFERENCES organizations (id) ON DELETE CASCADE,
            ticket_id uuid NOT NULL
                CONSTRAINT fk_csat_ratings_ticket_id_tickets
                REFERENCES tickets (id) ON DELETE CASCADE,
            customer_id uuid NOT NULL
                CONSTRAINT fk_csat_ratings_customer_id_customers
                REFERENCES customers (id) ON DELETE CASCADE,
            score smallint NOT NULL,
            comment varchar(1000),
            created_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT uq_csat_ratings_ticket_id UNIQUE (ticket_id),
            CONSTRAINT ck_csat_ratings_score CHECK (score BETWEEN 1 AND 5)
        );
        """
    )

    for table in ("sla_policies", "csat_ratings"):
        run_script(
            f"""
            ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;
            CREATE POLICY tenant_isolation ON {table}
                USING (org_id = app_org_id()) WITH CHECK (org_id = app_org_id());
            """
        )

    # Narrow cross-tenant lookups (SECURITY DEFINER), so RLS stays on for the app role:
    # - portal_org: resolve a public portal address before the customer signs in;
    # - sla_due_tickets / autoclose_due_tickets: ids the background job then processes one
    #   workspace at a time, with that workspace's tenant context.
    run_script(
        f"""
        CREATE FUNCTION portal_org(p_slug text) RETURNS TABLE (id uuid, name text, slug text)
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS
        $$ SELECT o.id, o.name::text, o.slug::text FROM organizations o
           WHERE o.slug = p_slug::citext $$;

        CREATE FUNCTION sla_due_tickets(p_now timestamptz)
        RETURNS TABLE (org_id uuid, ticket_id uuid)
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS
        $$ SELECT t.org_id, t.id FROM tickets t
           WHERE t.status IN {ACTIVE} AND t.sla_paused_at IS NULL
             AND ((t.first_responded_at IS NULL AND t.first_response_breached_at IS NULL
                   AND t.first_response_due_at <= p_now)
               OR (t.resolution_breached_at IS NULL AND t.resolution_due_at <= p_now))
           ORDER BY t.org_id LIMIT 1000 $$;

        CREATE FUNCTION autoclose_due_tickets(p_resolved_before timestamptz)
        RETURNS TABLE (org_id uuid, ticket_id uuid)
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS
        $$ SELECT t.org_id, t.id FROM tickets t
           WHERE t.status = 'RESOLVED' AND t.resolved_at <= p_resolved_before
           ORDER BY t.org_id LIMIT 1000 $$;

        REVOKE ALL ON FUNCTION portal_org(text) FROM PUBLIC;
        REVOKE ALL ON FUNCTION sla_due_tickets(timestamptz) FROM PUBLIC;
        REVOKE ALL ON FUNCTION autoclose_due_tickets(timestamptz) FROM PUBLIC;
        GRANT EXECUTE ON FUNCTION portal_org(text), sla_due_tickets(timestamptz),
            autoclose_due_tickets(timestamptz) TO {app_role};

        GRANT SELECT, INSERT, UPDATE, DELETE ON sla_policies TO {app_role};
        GRANT SELECT, INSERT ON csat_ratings TO {app_role};
        """  # noqa: S608  (constants only, no user input)
    )


def downgrade() -> None:
    run_script(
        """
        DROP FUNCTION IF EXISTS autoclose_due_tickets(timestamptz);
        DROP FUNCTION IF EXISTS sla_due_tickets(timestamptz);
        DROP FUNCTION IF EXISTS portal_org(text);
        DROP TABLE IF EXISTS csat_ratings, sla_policies;
        DROP INDEX IF EXISTS ix_tickets_resolved_at;
        DROP INDEX IF EXISTS ix_tickets_sla_resolution;
        DROP INDEX IF EXISTS ix_tickets_sla_first_response;
        ALTER TABLE tickets
            DROP COLUMN sla_paused_minutes,
            DROP COLUMN sla_paused_at,
            DROP COLUMN resolution_breached_at,
            DROP COLUMN first_response_breached_at,
            DROP COLUMN resolution_due_at,
            DROP COLUMN first_response_due_at;
        """
    )
