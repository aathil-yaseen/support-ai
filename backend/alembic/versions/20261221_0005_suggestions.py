"""Portal suggestion sessions: what knowledge was suggested and whether it helped.

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-21
"""

from collections.abc import Sequence

from supportai.core.config import get_settings
from supportai.core.sqlscript import run_script

revision: str = "0005"
down_revision: str | Sequence[str] | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    app_role = get_settings().app_db_role
    run_script(
        f"""
        CREATE TYPE suggestion_outcome AS ENUM ('SHOWN', 'RESOLVED', 'TICKET');

        CREATE TABLE knowledge_suggestion_sessions (
            id uuid PRIMARY KEY DEFAULT uuidv7(),
            org_id uuid NOT NULL
                CONSTRAINT fk_knowledge_suggestion_sessions_org_id_organizations
                REFERENCES organizations (id) ON DELETE CASCADE,
            customer_id uuid NOT NULL
                CONSTRAINT fk_knowledge_suggestion_sessions_customer_id_customers
                REFERENCES customers (id) ON DELETE CASCADE,
            session_key uuid NOT NULL,
            last_query varchar(500) NOT NULL,
            source_ids uuid[] NOT NULL DEFAULT '{{}}',
            outcome suggestion_outcome NOT NULL DEFAULT 'SHOWN',
            ticket_id uuid
                CONSTRAINT fk_knowledge_suggestion_sessions_ticket_id_tickets
                REFERENCES tickets (id) ON DELETE SET NULL,
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT uq_knowledge_suggestion_sessions_org_id
                UNIQUE (org_id, session_key)
        );

        ALTER TABLE knowledge_suggestion_sessions ENABLE ROW LEVEL SECURITY;
        CREATE POLICY tenant_isolation ON knowledge_suggestion_sessions
            USING (org_id = app_org_id()) WITH CHECK (org_id = app_org_id());
        GRANT SELECT, INSERT, UPDATE ON knowledge_suggestion_sessions TO {app_role};
        """
    )


def downgrade() -> None:
    run_script(
        """
        DROP TABLE IF EXISTS knowledge_suggestion_sessions;
        DROP TYPE IF EXISTS suggestion_outcome;
        """
    )
