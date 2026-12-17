"""Tickets: customers, tickets, messages, events, tags, attachments.

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-18
"""

from collections.abc import Sequence

from supportai.core.config import get_settings
from supportai.core.sqlscript import run_script

revision: str = "0002"
down_revision: str | Sequence[str] | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TENANT_TABLES = (
    "customers",
    "org_counters",
    "tickets",
    "ticket_messages",
    "ticket_events",
    "tags",
    "ticket_tags",
    "attachments",
)


def upgrade() -> None:
    app_role = get_settings().app_db_role

    run_script(
        """
        CREATE TYPE ticket_status AS ENUM
            ('OPEN', 'IN_PROGRESS', 'WAITING_FOR_CUSTOMER', 'RESOLVED', 'CLOSED');
        CREATE TYPE ticket_priority AS ENUM ('LOW', 'MEDIUM', 'HIGH', 'CRITICAL');
        CREATE TYPE ticket_channel AS ENUM ('PORTAL', 'WIDGET', 'EMAIL', 'AGENT', 'API');
        CREATE TYPE actor_type AS ENUM ('CUSTOMER', 'AGENT', 'AI', 'SYSTEM');
        CREATE TYPE message_visibility AS ENUM ('PUBLIC', 'INTERNAL');

        CREATE TABLE customers (
            id uuid PRIMARY KEY DEFAULT uuidv7(),
            org_id uuid NOT NULL
                CONSTRAINT fk_customers_org_id_organizations
                REFERENCES organizations (id) ON DELETE CASCADE,
            user_id uuid
                CONSTRAINT fk_customers_user_id_users REFERENCES users (id) ON DELETE SET NULL,
            email citext,
            name varchar(100),
            phone varchar(40),
            company varchar(100),
            locale varchar(20),
            metadata jsonb NOT NULL DEFAULT '{}',
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now()
        );
        CREATE UNIQUE INDEX uq_customers_org_email ON customers (org_id, email)
            WHERE email IS NOT NULL;
        CREATE INDEX ix_customers_org_created ON customers (org_id, created_at);

        CREATE TABLE org_counters (
            org_id uuid PRIMARY KEY
                CONSTRAINT fk_org_counters_org_id_organizations
                REFERENCES organizations (id) ON DELETE CASCADE,
            next_ticket_number integer NOT NULL
        );

        CREATE TABLE tickets (
            id uuid PRIMARY KEY DEFAULT uuidv7(),
            org_id uuid NOT NULL
                CONSTRAINT fk_tickets_org_id_organizations
                REFERENCES organizations (id) ON DELETE CASCADE,
            number integer NOT NULL,
            subject varchar(200) NOT NULL,
            status ticket_status NOT NULL,
            priority ticket_priority NOT NULL,
            channel ticket_channel NOT NULL,
            customer_id uuid NOT NULL
                CONSTRAINT fk_tickets_customer_id_customers
                REFERENCES customers (id) ON DELETE RESTRICT,
            assignee_id uuid
                CONSTRAINT fk_tickets_assignee_id_memberships
                REFERENCES memberships (id) ON DELETE SET NULL,
            first_responded_at timestamptz,
            resolved_at timestamptz,
            closed_at timestamptz,
            search tsvector,
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT uq_tickets_org_number UNIQUE (org_id, number)
        );
        CREATE INDEX ix_tickets_org_status_created ON tickets (org_id, status, created_at);
        CREATE INDEX ix_tickets_org_assignee_status ON tickets (org_id, assignee_id, status);
        CREATE INDEX ix_tickets_org_customer_created ON tickets (org_id, customer_id, created_at);
        CREATE INDEX ix_tickets_org_updated ON tickets (org_id, updated_at);
        CREATE INDEX ix_tickets_search ON tickets USING gin (search);

        CREATE TABLE ticket_messages (
            id uuid PRIMARY KEY DEFAULT uuidv7(),
            org_id uuid NOT NULL
                CONSTRAINT fk_ticket_messages_org_id_organizations
                REFERENCES organizations (id) ON DELETE CASCADE,
            ticket_id uuid NOT NULL
                CONSTRAINT fk_ticket_messages_ticket_id_tickets
                REFERENCES tickets (id) ON DELETE CASCADE,
            author_type actor_type NOT NULL,
            author_membership_id uuid
                CONSTRAINT fk_ticket_messages_author_membership_id_memberships
                REFERENCES memberships (id) ON DELETE SET NULL,
            author_customer_id uuid
                CONSTRAINT fk_ticket_messages_author_customer_id_customers
                REFERENCES customers (id) ON DELETE SET NULL,
            visibility message_visibility NOT NULL,
            body text NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now(),
            edited_at timestamptz
        );
        CREATE INDEX ix_ticket_messages_ticket_created ON ticket_messages (ticket_id, created_at);

        CREATE TABLE ticket_events (
            id uuid PRIMARY KEY DEFAULT uuidv7(),
            org_id uuid NOT NULL
                CONSTRAINT fk_ticket_events_org_id_organizations
                REFERENCES organizations (id) ON DELETE CASCADE,
            ticket_id uuid NOT NULL
                CONSTRAINT fk_ticket_events_ticket_id_tickets
                REFERENCES tickets (id) ON DELETE CASCADE,
            actor_type actor_type NOT NULL,
            actor_id uuid,
            type varchar(40) NOT NULL,
            data jsonb NOT NULL DEFAULT '{}',
            created_at timestamptz NOT NULL DEFAULT now()
        );
        CREATE INDEX ix_ticket_events_ticket_created ON ticket_events (ticket_id, created_at);

        CREATE TABLE tags (
            id uuid PRIMARY KEY DEFAULT uuidv7(),
            org_id uuid NOT NULL
                CONSTRAINT fk_tags_org_id_organizations
                REFERENCES organizations (id) ON DELETE CASCADE,
            name varchar(40) NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT uq_tags_org_name UNIQUE (org_id, name),
            CONSTRAINT ck_tags_lowercase CHECK (name = lower(name))
        );

        CREATE TABLE ticket_tags (
            ticket_id uuid NOT NULL
                CONSTRAINT fk_ticket_tags_ticket_id_tickets
                REFERENCES tickets (id) ON DELETE CASCADE,
            tag_id uuid NOT NULL
                CONSTRAINT fk_ticket_tags_tag_id_tags REFERENCES tags (id) ON DELETE CASCADE,
            org_id uuid NOT NULL
                CONSTRAINT fk_ticket_tags_org_id_organizations
                REFERENCES organizations (id) ON DELETE CASCADE,
            CONSTRAINT pk_ticket_tags PRIMARY KEY (ticket_id, tag_id)
        );

        CREATE TABLE attachments (
            id uuid PRIMARY KEY DEFAULT uuidv7(),
            org_id uuid NOT NULL
                CONSTRAINT fk_attachments_org_id_organizations
                REFERENCES organizations (id) ON DELETE CASCADE,
            ticket_id uuid
                CONSTRAINT fk_attachments_ticket_id_tickets
                REFERENCES tickets (id) ON DELETE CASCADE,
            message_id uuid
                CONSTRAINT fk_attachments_message_id_ticket_messages
                REFERENCES ticket_messages (id) ON DELETE CASCADE,
            filename varchar(255) NOT NULL,
            content_type varchar(100) NOT NULL,
            size_bytes integer NOT NULL,
            sha256 varchar(64) NOT NULL,
            storage_key varchar(100) NOT NULL,
            uploaded_by_type actor_type NOT NULL,
            uploaded_by_id uuid NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT uq_attachments_storage_key UNIQUE (storage_key)
        );
        CREATE INDEX ix_attachments_ticket ON attachments (ticket_id);
        """
    )

    for table in TENANT_TABLES:
        run_script(
            f"""
            ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;
            CREATE POLICY tenant_isolation ON {table}
                USING (org_id = app_org_id()) WITH CHECK (org_id = app_org_id());
            """
        )

    run_script(
        f"""
        GRANT SELECT, INSERT, UPDATE, DELETE ON
            customers, org_counters, tickets, ticket_messages, tags, ticket_tags, attachments
            TO {app_role};
        GRANT SELECT, INSERT ON ticket_events TO {app_role};
        """
    )


def downgrade() -> None:
    run_script(
        """
        DROP TABLE IF EXISTS attachments, ticket_tags, tags, ticket_events, ticket_messages,
            tickets, org_counters, customers CASCADE;
        DROP TYPE IF EXISTS message_visibility, actor_type, ticket_channel, ticket_priority,
            ticket_status;
        """
    )
