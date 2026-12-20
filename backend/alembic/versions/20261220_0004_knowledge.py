"""Knowledge base: sources, versions and chunks with embeddings and full-text search.

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-20
"""

from collections.abc import Sequence

from supportai.core.config import get_settings
from supportai.core.sqlscript import run_script

revision: str = "0004"
down_revision: str | Sequence[str] | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    app_role = get_settings().app_db_role

    # pgvector is not a trusted extension: the database setup creates it as a superuser.
    run_script(
        """
        CREATE TYPE knowledge_source_type AS ENUM ('FILE', 'URL', 'FAQ', 'ARTICLE');
        CREATE TYPE knowledge_visibility AS ENUM ('PUBLIC', 'INTERNAL');
        CREATE TYPE knowledge_source_status AS ENUM ('PENDING', 'PROCESSING', 'READY', 'FAILED');

        CREATE TABLE knowledge_sources (
            id uuid PRIMARY KEY DEFAULT uuidv7(),
            org_id uuid NOT NULL
                CONSTRAINT fk_knowledge_sources_org_id_organizations
                REFERENCES organizations (id) ON DELETE CASCADE,
            type knowledge_source_type NOT NULL,
            title varchar(300) NOT NULL,
            visibility knowledge_visibility NOT NULL,
            status knowledge_source_status NOT NULL DEFAULT 'PENDING',
            error varchar(500),
            revision integer NOT NULL DEFAULT 1,
            current_version integer NOT NULL DEFAULT 0,
            chunk_count integer NOT NULL DEFAULT 0,
            checksum varchar(64),
            embedding_model varchar(100),
            source_url varchar(2048),
            file_storage_key varchar(100),
            file_name varchar(200),
            mime_type varchar(120),
            size_bytes bigint,
            content text,
            last_ingested_at timestamptz,
            created_by uuid
                CONSTRAINT fk_knowledge_sources_created_by_memberships
                REFERENCES memberships (id) ON DELETE SET NULL,
            deleted_at timestamptz,
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now()
        );
        CREATE INDEX ix_knowledge_sources_org_updated ON knowledge_sources (org_id, updated_at DESC)
            WHERE deleted_at IS NULL;

        CREATE TABLE knowledge_source_versions (
            id uuid PRIMARY KEY DEFAULT uuidv7(),
            org_id uuid NOT NULL
                CONSTRAINT fk_knowledge_source_versions_org_id_organizations
                REFERENCES organizations (id) ON DELETE CASCADE,
            source_id uuid NOT NULL
                CONSTRAINT fk_knowledge_source_versions_source_id_knowledge_sources
                REFERENCES knowledge_sources (id) ON DELETE CASCADE,
            version integer NOT NULL,
            checksum varchar(64) NOT NULL,
            chunk_count integer NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now()
        );
        CREATE INDEX ix_knowledge_source_versions_source_id
            ON knowledge_source_versions (source_id);

        CREATE TABLE knowledge_chunks (
            id uuid PRIMARY KEY DEFAULT uuidv7(),
            org_id uuid NOT NULL
                CONSTRAINT fk_knowledge_chunks_org_id_organizations
                REFERENCES organizations (id) ON DELETE CASCADE,
            source_id uuid NOT NULL
                CONSTRAINT fk_knowledge_chunks_source_id_knowledge_sources
                REFERENCES knowledge_sources (id) ON DELETE CASCADE,
            source_version integer NOT NULL,
            chunk_index integer NOT NULL,
            visibility knowledge_visibility NOT NULL,
            heading_path text NOT NULL DEFAULT '',
            content text NOT NULL,
            token_count integer NOT NULL,
            page integer,
            embedding vector(384) NOT NULL,
            embedding_model varchar(100) NOT NULL,
            search tsvector GENERATED ALWAYS AS
                (to_tsvector('english', heading_path || ' ' || content)) STORED
        );
        CREATE INDEX ix_knowledge_chunks_source
            ON knowledge_chunks (org_id, source_id, chunk_index);
        CREATE INDEX ix_knowledge_chunks_search ON knowledge_chunks USING gin (search);
        CREATE INDEX ix_knowledge_chunks_embedding ON knowledge_chunks
            USING hnsw (embedding vector_cosine_ops) WITH (m = 16, ef_construction = 64);
        """
    )
    for table in ("knowledge_sources", "knowledge_source_versions", "knowledge_chunks"):
        run_script(
            f"""
            ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;
            CREATE POLICY tenant_isolation ON {table}
                USING (org_id = app_org_id()) WITH CHECK (org_id = app_org_id());
            """
        )
    run_script(
        f"""
        GRANT SELECT, INSERT, UPDATE ON knowledge_sources TO {app_role};
        GRANT SELECT, INSERT ON knowledge_source_versions TO {app_role};
        GRANT SELECT, INSERT, DELETE ON knowledge_chunks TO {app_role};
        GRANT UPDATE (visibility) ON knowledge_chunks TO {app_role};
        """
    )


def downgrade() -> None:
    run_script(
        """
        DROP TABLE IF EXISTS knowledge_chunks, knowledge_source_versions, knowledge_sources;
        DROP TYPE IF EXISTS knowledge_source_status, knowledge_visibility, knowledge_source_type;
        """
    )
