"""多客户端接入基础：主体可配置作用域 + API 访问令牌（PAT）

- `principals.scopes` 把作用域从“按类型写死”变成数据，登录时读取；
- `api_tokens` 为桌面客户端/本地服务提供可撤销的长期令牌（只存 SHA-256 摘要）；
- `dsh.authenticate_api_token` 以 SECURITY DEFINER 跨主体查询令牌，供认证入口调用。

Revision ID: 0015_api_tokens
Revises: 0014_agent_last_job
Create Date: 2026-12-23
"""

from __future__ import annotations

from alembic import op

revision = "0015_api_tokens"
down_revision = "0014_agent_last_job"
branch_labels = None
depends_on = None

_SCOPE_DEFAULT_SQL = """
UPDATE dsh.principals
SET scopes = CASE principal_type
    WHEN 'HUMAN'   THEN ARRAY['memory:read','memory:write','memory:admin','audit:read','agent:invoke']
    WHEN 'AGENT'   THEN ARRAY['memory:read','memory:write','agent:invoke']
    WHEN 'PERSONA' THEN ARRAY['memory:read','memory:write']
    WHEN 'SERVICE' THEN ARRAY['memory:read','memory:write','audit:read']
    ELSE ARRAY['memory:read']
END
WHERE scopes IS NULL
"""


def upgrade() -> None:
    op.execute("ALTER TABLE dsh.principals ADD COLUMN IF NOT EXISTS scopes text[]")
    op.execute(_SCOPE_DEFAULT_SQL)

    op.execute(
        """
        CREATE OR REPLACE FUNCTION dsh.has_scope(p_scope text) RETURNS boolean
        LANGUAGE sql STABLE
        AS $$
            SELECT coalesce(p_scope = ANY (
                string_to_array(nullif(current_setting('app.scopes', true), ''), ',')
            ), false)
        $$
        """
    )

    op.execute(
        """
        CREATE TABLE IF NOT EXISTS dsh.api_tokens (
            token_id      uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            principal_id  uuid NOT NULL REFERENCES dsh.principals(principal_id) ON DELETE CASCADE,
            client_label  text NOT NULL,
            token_hash    text NOT NULL UNIQUE,
            scopes        text[] NOT NULL,
            expires_at    timestamptz,
            revoked_at    timestamptz,
            last_used_at  timestamptz,
            created_by    uuid REFERENCES dsh.principals(principal_id),
            created_at    timestamptz NOT NULL DEFAULT now()
        )
        """
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_api_tokens_principal ON dsh.api_tokens(principal_id)"
    )

    op.execute("ALTER TABLE dsh.api_tokens ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE dsh.api_tokens FORCE ROW LEVEL SECURITY")
    op.execute(
        """
        CREATE POLICY api_tokens_owner ON dsh.api_tokens
        FOR ALL
        USING (
            principal_id = dsh.current_principal()
            OR dsh.has_scope('memory:admin')
        )
        WITH CHECK (
            principal_id = dsh.current_principal()
            OR dsh.has_scope('memory:admin')
        )
        """
    )
    op.execute(
        "GRANT SELECT, INSERT, UPDATE, DELETE ON dsh.api_tokens TO dsh_app"
    )

    # 认证入口用：按摘要查有效令牌，并刷新 last_used_at；不向调用方暴露主体外数据
    op.execute(
        """
        CREATE OR REPLACE FUNCTION dsh.authenticate_api_token(p_hash text)
        RETURNS TABLE (
            token_id uuid,
            principal_id uuid,
            scopes text[],
            client_label text
        )
        LANGUAGE sql SECURITY DEFINER SET search_path = dsh, pg_temp
        AS $$
            UPDATE dsh.api_tokens t
               SET last_used_at = now()
             WHERE t.token_hash = p_hash
               AND t.revoked_at IS NULL
               AND (t.expires_at IS NULL OR t.expires_at > now())
               AND EXISTS (
                   SELECT 1 FROM dsh.principals p
                   WHERE p.principal_id = t.principal_id
                     AND p.status = 'ACTIVE'
               )
            RETURNING t.token_id, t.principal_id, t.scopes, t.client_label
        $$
        """
    )
    op.execute(
        "GRANT EXECUTE ON FUNCTION dsh.authenticate_api_token(text) TO dsh_app"
    )


def downgrade() -> None:
    op.execute("DROP FUNCTION IF EXISTS dsh.authenticate_api_token(text)")
    op.execute("DROP TABLE IF EXISTS dsh.api_tokens")
    op.execute("ALTER TABLE dsh.principals DROP COLUMN IF EXISTS scopes")
    op.execute("DROP FUNCTION IF EXISTS dsh.has_scope(text)")
