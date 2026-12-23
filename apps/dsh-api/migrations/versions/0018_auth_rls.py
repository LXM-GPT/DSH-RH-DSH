"""认证表 RLS 收口

对 principals / principal_credentials / refresh_tokens / agent_bindings 启用 FORCE RLS：
- 登录、注册、刷新使用“无主体上下文”的会话，显式放行；
- 已认证会话只能看到自己、名下主体，或共享空间成员的目录信息；
- 口令轮换、刷新令牌、Agent 绑定按主体归属限制；
- 跨账号的显式分享通过 SECURITY DEFINER 函数查主体目录，不依赖宽泛 RLS。

Revision ID: 0018_auth_rls
Revises: 0017_isolation
Create Date: 2026-12-23
"""

from __future__ import annotations

from alembic import op

revision = "0018_auth_rls"
down_revision = "0017_isolation"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 当前主体类型（避免在 policies 中查询 principals 造成递归）
    op.execute(
        """
        CREATE OR REPLACE FUNCTION dsh.current_principal_type() RETURNS text
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = dsh, pg_temp
        AS $$
            SELECT principal_type FROM dsh.principals
            WHERE principal_id = dsh.current_principal()
        $$
        """
    )
    # 显式分享时查询目标主体（不依赖宽泛 RLS）
    op.execute(
        """
        CREATE OR REPLACE FUNCTION dsh.principal_directory_card(p_id uuid)
        RETURNS TABLE (
            principal_id uuid,
            principal_type text,
            display_name text,
            status text,
            scopes text[]
        )
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = dsh, pg_temp
        AS $$
            SELECT p.principal_id, p.principal_type, p.display_name, p.status, p.scopes
            FROM dsh.principals p
            WHERE p.principal_id = p_id
        $$
        """
    )
    op.execute(
        """
        CREATE OR REPLACE FUNCTION dsh.principal_name_exists(p_name text) RETURNS boolean
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = dsh, pg_temp
        AS $$
            SELECT EXISTS (
                SELECT 1 FROM dsh.principals
                WHERE lower(display_name) = lower(p_name)
            )
        $$
        """
    )
    op.execute(
        """
        CREATE OR REPLACE FUNCTION dsh.agent_owner_of(p_agent uuid) RETURNS uuid
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = dsh, pg_temp
        AS $$
            SELECT owner_principal_id FROM dsh.agent_owners
            WHERE agent_principal_id = p_agent
        $$
        """
    )
    # 被共享空间包含的主体，其目录信息对该空间成员可见（用于成员列表）
    op.execute(
        """
        CREATE OR REPLACE FUNCTION dsh.principal_readable(p_target uuid) RETURNS boolean
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = dsh, pg_temp
        AS $$
            SELECT dsh.is_principal_visible(p_target)
                OR EXISTS (
                    SELECT 1 FROM dsh.space_memberships m
                    WHERE m.principal_id = p_target
                      AND dsh.can_read_space(m.space_id)
                )
        $$
        """
    )
    for fn in (
        "current_principal_type()",
        "principal_directory_card(uuid)",
        "principal_name_exists(text)",
        "agent_owner_of(uuid)",
        "principal_readable(uuid)",
    ):
        op.execute(f"GRANT EXECUTE ON FUNCTION dsh.{fn} TO dsh_app")

    # ---- principals ----
    op.execute("ALTER TABLE dsh.principals ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE dsh.principals FORCE ROW LEVEL SECURITY")
    op.execute(
        """
        CREATE POLICY principals_read ON dsh.principals
        FOR SELECT USING (
            dsh.current_principal() IS NULL
            OR dsh.principal_readable(principal_id)
        )
        """
    )
    op.execute(
        """
        CREATE POLICY principals_insert ON dsh.principals
        FOR INSERT WITH CHECK (
            dsh.current_principal() IS NULL
            OR (
                dsh.has_scope('memory:admin')
                AND dsh.current_principal_type() = 'HUMAN'
            )
        )
        """
    )
    op.execute(
        """
        CREATE POLICY principals_update ON dsh.principals
        FOR UPDATE USING (
            dsh.current_principal() IS NULL
            OR dsh.can_manage_principal(principal_id)
        )
        WITH CHECK (
            dsh.current_principal() IS NULL
            OR dsh.can_manage_principal(principal_id)
        )
        """
    )

    # ---- 口令凭证 ----
    op.execute("ALTER TABLE dsh.principal_credentials ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE dsh.principal_credentials FORCE ROW LEVEL SECURITY")
    op.execute(
        """
        CREATE POLICY principal_credentials_read ON dsh.principal_credentials
        FOR SELECT USING (
            dsh.current_principal() IS NULL
            OR dsh.is_principal_visible(principal_id)
            OR dsh.can_manage_principal(principal_id)
        )
        """
    )
    op.execute(
        """
        CREATE POLICY principal_credentials_insert ON dsh.principal_credentials
        FOR INSERT WITH CHECK (
            dsh.current_principal() IS NULL
            OR dsh.can_manage_principal(principal_id)
        )
        """
    )
    op.execute(
        """
        CREATE POLICY principal_credentials_update ON dsh.principal_credentials
        FOR UPDATE USING (dsh.can_manage_principal(principal_id))
        WITH CHECK (dsh.can_manage_principal(principal_id))
        """
    )

    # ---- 刷新令牌 ----
    op.execute("ALTER TABLE dsh.refresh_tokens ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE dsh.refresh_tokens FORCE ROW LEVEL SECURITY")
    op.execute(
        """
        CREATE POLICY refresh_tokens_owner ON dsh.refresh_tokens
        FOR ALL
        USING (
            dsh.current_principal() IS NULL
            OR principal_id = dsh.current_principal()
        )
        WITH CHECK (
            dsh.current_principal() IS NULL
            OR principal_id = dsh.current_principal()
        )
        """
    )

    # ---- Agent 运行时绑定 ----
    op.execute("ALTER TABLE dsh.agent_bindings ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE dsh.agent_bindings FORCE ROW LEVEL SECURITY")
    op.execute(
        """
        CREATE POLICY agent_bindings_owner ON dsh.agent_bindings
        FOR ALL
        USING (dsh.can_manage_principal(agent_principal_id))
        WITH CHECK (dsh.can_manage_principal(agent_principal_id))
        """
    )


def downgrade() -> None:
    op.execute("DROP POLICY IF EXISTS agent_bindings_owner ON dsh.agent_bindings")
    op.execute("ALTER TABLE dsh.agent_bindings NO FORCE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE dsh.agent_bindings DISABLE ROW LEVEL SECURITY")
    op.execute("DROP POLICY IF EXISTS refresh_tokens_owner ON dsh.refresh_tokens")
    op.execute("ALTER TABLE dsh.refresh_tokens NO FORCE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE dsh.refresh_tokens DISABLE ROW LEVEL SECURITY")
    op.execute("DROP POLICY IF EXISTS principal_credentials_update ON dsh.principal_credentials")
    op.execute("DROP POLICY IF EXISTS principal_credentials_insert ON dsh.principal_credentials")
    op.execute("DROP POLICY IF EXISTS principal_credentials_read ON dsh.principal_credentials")
    op.execute("ALTER TABLE dsh.principal_credentials NO FORCE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE dsh.principal_credentials DISABLE ROW LEVEL SECURITY")
    op.execute("DROP POLICY IF EXISTS principals_update ON dsh.principals")
    op.execute("DROP POLICY IF EXISTS principals_insert ON dsh.principals")
    op.execute("DROP POLICY IF EXISTS principals_read ON dsh.principals")
    op.execute("ALTER TABLE dsh.principals NO FORCE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE dsh.principals DISABLE ROW LEVEL SECURITY")
    for fn in (
        "principal_readable(uuid)",
        "agent_owner_of(uuid)",
        "principal_name_exists(text)",
        "principal_directory_card(uuid)",
        "current_principal_type()",
    ):
        op.execute(f"DROP FUNCTION IF EXISTS dsh.{fn}")
