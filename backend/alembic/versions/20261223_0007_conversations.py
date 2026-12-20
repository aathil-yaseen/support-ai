"""Customer chat: conversations with the AI assistant in the portal.

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-23
"""

from collections.abc import Sequence

from supportai.core.config import get_settings
from supportai.core.sqlscript import run_script

revision: str = "0007"
down_revision: str | Sequence[str] | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    app_role = get_settings().app_db_role
    run_script(
        f"""
        ALTER TYPE ai_feature ADD VALUE IF NOT EXISTS 'CHAT';
        CREATE TYPE conversation_status AS ENUM ('ACTIVE', 'HANDED_OFF', 'CLOSED');
        CREATE TYPE conversation_role AS ENUM ('USER', 'ASSISTANT');

        CREATE TABLE conversations (
            id uuid PRIMARY KEY DEFAULT uuidv7(),
            org_id uuid NOT NULL
                CONSTRAINT fk_conversations_org_id_organizations
                REFERENCES organizations (id) ON DELETE CASCADE,
            customer_id uuid NOT NULL
                CONSTRAINT fk_conversations_customer_id_customers
                REFERENCES customers (id) ON DELETE CASCADE,
            status conversation_status NOT NULL DEFAULT 'ACTIVE',
            ticket_id uuid
                CONSTRAINT fk_conversations_ticket_id_tickets
                REFERENCES tickets (id) ON DELETE SET NULL,
            resolved_by_ai boolean,
            created_at timestamptz NOT NULL DEFAULT now(),
            last_message_at timestamptz NOT NULL DEFAULT now()
        );
        CREATE INDEX ix_conversations_org_id_last_message_at
            ON conversations (org_id, last_message_at);
        CREATE INDEX ix_conversations_customer_id ON conversations (customer_id);

        CREATE TABLE conversation_messages (
            id uuid PRIMARY KEY DEFAULT uuidv7(),
            org_id uuid NOT NULL
                CONSTRAINT fk_conversation_messages_org_id_organizations
                REFERENCES organizations (id) ON DELETE CASCADE,
            conversation_id uuid NOT NULL
                CONSTRAINT fk_conversation_messages_conversation_id_conversations
                REFERENCES conversations (id) ON DELETE CASCADE,
            role conversation_role NOT NULL,
            content jsonb NOT NULL,
            display_text text,
            segments jsonb,
            sources jsonb,
            tools_used jsonb,
            created_at timestamptz NOT NULL DEFAULT now()
        );
        CREATE INDEX ix_conversation_messages_conversation_id_created_at
            ON conversation_messages (conversation_id, created_at);

        ALTER TABLE ai_runs ADD COLUMN conversation_id uuid
            CONSTRAINT fk_ai_runs_conversation_id_conversations
            REFERENCES conversations (id) ON DELETE SET NULL;
        CREATE INDEX ix_ai_runs_conversation_id ON ai_runs (conversation_id);

        ALTER TABLE conversations ENABLE ROW LEVEL SECURITY;
        CREATE POLICY tenant_isolation ON conversations
            USING (org_id = app_org_id()) WITH CHECK (org_id = app_org_id());
        ALTER TABLE conversation_messages ENABLE ROW LEVEL SECURITY;
        CREATE POLICY tenant_isolation ON conversation_messages
            USING (org_id = app_org_id()) WITH CHECK (org_id = app_org_id());
        GRANT SELECT, INSERT, UPDATE ON conversations TO {app_role};
        GRANT SELECT, INSERT, UPDATE, DELETE ON conversation_messages TO {app_role};
        """
    )


def downgrade() -> None:
    run_script(
        """
        DROP INDEX IF EXISTS ix_ai_runs_conversation_id;
        ALTER TABLE ai_runs DROP COLUMN IF EXISTS conversation_id;
        DROP TABLE IF EXISTS conversation_messages;
        DROP TABLE IF EXISTS conversations;
        DROP TYPE IF EXISTS conversation_role;
        DROP TYPE IF EXISTS conversation_status;
        -- PostgreSQL cannot remove an enum value, so 'CHAT' stays in ai_feature
        """
    )
