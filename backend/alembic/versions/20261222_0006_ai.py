"""AI: a record of every model call, and per-ticket AI results (embedding, triage, summary).

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-22
"""

from collections.abc import Sequence

from supportai.core.config import get_settings
from supportai.core.sqlscript import run_script

revision: str = "0006"
down_revision: str | Sequence[str] | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    app_role = get_settings().app_db_role
    run_script(
        f"""
        CREATE TYPE ai_feature AS ENUM ('TRIAGE', 'SUMMARY', 'DRAFT');
        CREATE TYPE ai_run_status AS ENUM
            ('SUCCESS', 'REFUSAL', 'TRUNCATED', 'INVALID_OUTPUT', 'ERROR');

        CREATE TABLE ai_runs (
            id uuid PRIMARY KEY DEFAULT uuidv7(),
            org_id uuid NOT NULL
                CONSTRAINT fk_ai_runs_org_id_organizations
                REFERENCES organizations (id) ON DELETE CASCADE,
            feature ai_feature NOT NULL,
            prompt_version varchar(40) NOT NULL,
            model varchar(80) NOT NULL,
            model_served varchar(80),
            status ai_run_status NOT NULL,
            input_tokens integer NOT NULL DEFAULT 0,
            output_tokens integer NOT NULL DEFAULT 0,
            cache_read_tokens integer NOT NULL DEFAULT 0,
            cache_write_tokens integer NOT NULL DEFAULT 0,
            cost_usd numeric(12, 6) NOT NULL DEFAULT 0,
            latency_ms integer NOT NULL DEFAULT 0,
            error_code varchar(80),
            request_id varchar(120),
            ticket_id uuid
                CONSTRAINT fk_ai_runs_ticket_id_tickets
                REFERENCES tickets (id) ON DELETE SET NULL,
            membership_id uuid
                CONSTRAINT fk_ai_runs_membership_id_memberships
                REFERENCES memberships (id) ON DELETE SET NULL,
            retrieval jsonb,
            created_at timestamptz NOT NULL DEFAULT now()
        );
        CREATE INDEX ix_ai_runs_org_id_created_at ON ai_runs (org_id, created_at);
        CREATE INDEX ix_ai_runs_ticket_id ON ai_runs (ticket_id);

        CREATE TABLE ticket_insights (
            ticket_id uuid PRIMARY KEY
                CONSTRAINT fk_ticket_insights_ticket_id_tickets
                REFERENCES tickets (id) ON DELETE CASCADE,
            org_id uuid NOT NULL
                CONSTRAINT fk_ticket_insights_org_id_organizations
                REFERENCES organizations (id) ON DELETE CASCADE,
            embedding vector(384),
            embedding_model varchar(120),
            triage jsonb,
            triage_run_id uuid
                CONSTRAINT fk_ticket_insights_triage_run_id_ai_runs
                REFERENCES ai_runs (id) ON DELETE SET NULL,
            triaged_at timestamptz,
            summary text,
            summary_run_id uuid
                CONSTRAINT fk_ticket_insights_summary_run_id_ai_runs
                REFERENCES ai_runs (id) ON DELETE SET NULL,
            summary_message_count integer NOT NULL DEFAULT 0,
            summarized_at timestamptz,
            updated_at timestamptz NOT NULL DEFAULT now()
        );
        CREATE INDEX ix_ticket_insights_embedding ON ticket_insights
            USING hnsw (embedding vector_cosine_ops) WITH (m = 16, ef_construction = 64);

        ALTER TABLE ai_runs ENABLE ROW LEVEL SECURITY;
        CREATE POLICY tenant_isolation ON ai_runs
            USING (org_id = app_org_id()) WITH CHECK (org_id = app_org_id());
        ALTER TABLE ticket_insights ENABLE ROW LEVEL SECURITY;
        CREATE POLICY tenant_isolation ON ticket_insights
            USING (org_id = app_org_id()) WITH CHECK (org_id = app_org_id());
        GRANT SELECT, INSERT ON ai_runs TO {app_role};
        GRANT SELECT, INSERT, UPDATE ON ticket_insights TO {app_role};
        """
    )


def downgrade() -> None:
    run_script(
        """
        DROP TABLE IF EXISTS ticket_insights;
        DROP TABLE IF EXISTS ai_runs;
        DROP TYPE IF EXISTS ai_run_status;
        DROP TYPE IF EXISTS ai_feature;
        """
    )
