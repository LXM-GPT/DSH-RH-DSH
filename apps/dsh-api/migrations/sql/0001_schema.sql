-- =============================================================================
-- DSH 记忆基础设施 · 基线 Schema（PostgreSQL 16 + pgvector）
-- 覆盖 D1 身份 / D2 Space / D3 Memory Object / D4 操作 / D5 权限 /
--      D7 关系 / D8 溯源 / D9 版本 / D10 生命周期 / D11 删除审计 /
--      D12 转换 / D13 多模态 / D14 Agent 绑定 / D16 评估维护
-- =============================================================================

CREATE SCHEMA IF NOT EXISTS dsh;

-- ---------------------------------------------------------------------------
-- D1 身份与主体
-- ---------------------------------------------------------------------------
CREATE TABLE dsh.principals (
    principal_id   uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    principal_type text NOT NULL CHECK (principal_type IN ('HUMAN','AGENT','PERSONA','SERVICE')),
    display_name   text NOT NULL,
    status         text NOT NULL DEFAULT 'ACTIVE' CHECK (status IN ('ACTIVE','DISABLED')),
    created_at     timestamptz NOT NULL DEFAULT now(),
    disabled_at    timestamptz
);

CREATE UNIQUE INDEX ux_principals_display_name ON dsh.principals (lower(display_name));

CREATE TABLE dsh.principal_credentials (
    principal_id  uuid PRIMARY KEY REFERENCES dsh.principals(principal_id) ON DELETE CASCADE,
    password_hash text NOT NULL,
    updated_at    timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE dsh.refresh_tokens (
    token_id     uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    principal_id uuid NOT NULL REFERENCES dsh.principals(principal_id) ON DELETE CASCADE,
    token_hash   text NOT NULL UNIQUE,
    scopes       text[] NOT NULL,
    expires_at   timestamptz NOT NULL,
    revoked_at   timestamptz,
    created_at   timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ix_refresh_tokens_principal ON dsh.refresh_tokens(principal_id);

CREATE TABLE dsh.agent_bindings (
    agent_principal_id uuid PRIMARY KEY REFERENCES dsh.principals(principal_id) ON DELETE CASCADE,
    runtime_kind       text NOT NULL,
    runtime_ref        text,
    model_provider     text,
    model_name         text,
    updated_at         timestamptz NOT NULL DEFAULT now()
);

-- ---------------------------------------------------------------------------
-- D2 Memory Space
-- ---------------------------------------------------------------------------
CREATE TABLE dsh.memory_spaces (
    space_id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    space_type        text NOT NULL CHECK (space_type IN ('PRIVATE','PROJECT','SHARED','ORGANIZATION')),
    name              text NOT NULL,
    description       text,
    owner_principal_id uuid NOT NULL REFERENCES dsh.principals(principal_id),
    parent_space_id   uuid REFERENCES dsh.memory_spaces(space_id),
    status            text NOT NULL DEFAULT 'ACTIVE' CHECK (status IN ('ACTIVE','ARCHIVED','DELETED')),
    created_at        timestamptz NOT NULL DEFAULT now(),
    archived_at       timestamptz
);
CREATE INDEX ix_memory_spaces_owner ON dsh.memory_spaces(owner_principal_id);

CREATE TABLE dsh.space_memberships (
    space_id     uuid NOT NULL REFERENCES dsh.memory_spaces(space_id) ON DELETE CASCADE,
    principal_id uuid NOT NULL REFERENCES dsh.principals(principal_id) ON DELETE CASCADE,
    role         text NOT NULL CHECK (role IN ('OWNER','ADMIN','EDITOR','VIEWER')),
    joined_at    timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (space_id, principal_id)
);

-- ---------------------------------------------------------------------------
-- D3 Memory Object / D9 版本 / D10 生命周期
-- ---------------------------------------------------------------------------
CREATE TABLE dsh.memory_objects (
    object_id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    space_id           uuid NOT NULL REFERENCES dsh.memory_spaces(space_id),
    object_type        text NOT NULL CHECK (object_type IN
                        ('FACT','PREFERENCE','EVENT','EXPERIENCE','REFLECTION','KNOWLEDGE','DOCUMENT','NOTE')),
    title              text NOT NULL,
    owner_principal_id uuid NOT NULL REFERENCES dsh.principals(principal_id),
    status             text NOT NULL DEFAULT 'ACTIVE' CHECK (status IN ('ACTIVE','ARCHIVED','DELETED','PURGED')),
    current_version_no int NOT NULL DEFAULT 0,
    created_at         timestamptz NOT NULL DEFAULT now(),
    updated_at         timestamptz NOT NULL DEFAULT now(),
    deleted_at         timestamptz
);
CREATE INDEX ix_memory_objects_space ON dsh.memory_objects(space_id);
CREATE INDEX ix_memory_objects_owner ON dsh.memory_objects(owner_principal_id);

CREATE TABLE dsh.memory_object_versions (
    version_id     uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    object_id      uuid NOT NULL REFERENCES dsh.memory_objects(object_id) ON DELETE CASCADE,
    version_no     int NOT NULL CHECK (version_no > 0),
    content        jsonb NOT NULL,
    content_text   text NOT NULL,
    content_hash   text NOT NULL,
    change_summary text,
    created_by     uuid NOT NULL REFERENCES dsh.principals(principal_id),
    created_at     timestamptz NOT NULL DEFAULT now(),
    UNIQUE (object_id, version_no)
);

CREATE TABLE dsh.memory_object_states (
    state_id   uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    object_id  uuid NOT NULL REFERENCES dsh.memory_objects(object_id) ON DELETE CASCADE,
    version_no int NOT NULL,
    state_kind text NOT NULL CHECK (state_kind IN ('SOURCE','PROJECTION','DERIVED','PUBLISHED')),
    source_ref text,
    recorded_at timestamptz NOT NULL DEFAULT now()
);

-- ---------------------------------------------------------------------------
-- D7 关系
-- ---------------------------------------------------------------------------
CREATE TABLE dsh.memory_relations (
    relation_id    uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    from_object_id uuid NOT NULL REFERENCES dsh.memory_objects(object_id) ON DELETE CASCADE,
    to_object_id   uuid NOT NULL REFERENCES dsh.memory_objects(object_id) ON DELETE CASCADE,
    relation_type  text NOT NULL CHECK (relation_type IN
                    ('PARENT_CHILD','REFERENCES','DERIVED_FROM','SUPERSEDES','SUPPORTS','CONTRADICTS','DEPENDS_ON','VERSION_OF')),
    status         text NOT NULL DEFAULT 'ACTIVE' CHECK (status IN ('ACTIVE','REMOVED')),
    created_by     uuid NOT NULL REFERENCES dsh.principals(principal_id),
    created_at     timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT ck_relation_not_self CHECK (from_object_id <> to_object_id)
);

-- ---------------------------------------------------------------------------
-- D8 溯源
-- ---------------------------------------------------------------------------
CREATE TABLE dsh.provenance_records (
    provenance_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    object_id     uuid NOT NULL REFERENCES dsh.memory_objects(object_id) ON DELETE CASCADE,
    version_no    int NOT NULL,
    source_type   text NOT NULL CHECK (source_type IN
                   ('USER_INPUT','AGENT_OUTPUT','IMPORT','TRANSFORMATION','PUBLICATION','DERIVATION')),
    source_ref    text,
    source_excerpt text,
    confidence    numeric(4,3) CHECK (confidence IS NULL OR (confidence >= 0 AND confidence <= 1)),
    recorded_by   uuid REFERENCES dsh.principals(principal_id),
    recorded_at   timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ix_provenance_object ON dsh.provenance_records(object_id, version_no);

-- ---------------------------------------------------------------------------
-- D5 权限：共享授权 / 访问决策 / 交付 / 数据出站
-- ---------------------------------------------------------------------------
CREATE TABLE dsh.share_grants (
    grant_id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    resource_kind       text NOT NULL CHECK (resource_kind IN ('OBJECT','SPACE')),
    resource_id         uuid NOT NULL,
    grantor_principal_id uuid NOT NULL REFERENCES dsh.principals(principal_id),
    grantee_principal_id uuid NOT NULL REFERENCES dsh.principals(principal_id),
    permissions         text[] NOT NULL CHECK (array_length(permissions, 1) > 0),
    status              text NOT NULL DEFAULT 'ACTIVE' CHECK (status IN ('ACTIVE','REVOKED')),
    created_at          timestamptz NOT NULL DEFAULT now(),
    expires_at          timestamptz,
    revoked_at          timestamptz,
    revoked_by          uuid REFERENCES dsh.principals(principal_id),
    revoke_reason       text,
    CONSTRAINT ck_grant_permissions CHECK
        (permissions <@ ARRAY['READ','WRITE','DELETE','ADMIN']::text[])
);
CREATE INDEX ix_share_grants_resource ON dsh.share_grants(resource_kind, resource_id);
CREATE INDEX ix_share_grants_grantee ON dsh.share_grants(grantee_principal_id);

CREATE TABLE dsh.access_decisions (
    decision_id   uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    principal_id  uuid NOT NULL REFERENCES dsh.principals(principal_id),
    resource_kind text NOT NULL CHECK (resource_kind IN ('OBJECT','SPACE')),
    resource_id   uuid NOT NULL,
    operation     text NOT NULL CHECK (operation IN ('READ','WRITE','DELETE','ADMIN','EGRESS')),
    decision      text NOT NULL CHECK (decision IN ('ALLOW','DENY')),
    reason        text NOT NULL,
    factors       jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at    timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ix_access_decisions_principal ON dsh.access_decisions(principal_id);

CREATE TABLE dsh.access_deliveries (
    delivery_id    uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    decision_id    uuid NOT NULL REFERENCES dsh.access_decisions(decision_id) ON DELETE CASCADE,
    version_no     int NOT NULL,
    payload_digest text NOT NULL,
    delivered_at   timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE dsh.egress_authorizations (
    egress_auth_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    principal_id   uuid NOT NULL REFERENCES dsh.principals(principal_id) ON DELETE CASCADE,
    provider       text NOT NULL,
    purpose        text NOT NULL,
    allowed_scopes text[] NOT NULL DEFAULT ARRAY['memory:read']::text[],
    status         text NOT NULL DEFAULT 'ACTIVE' CHECK (status IN ('ACTIVE','REVOKED')),
    created_at     timestamptz NOT NULL DEFAULT now(),
    expires_at     timestamptz,
    revoked_at     timestamptz
);

CREATE TABLE dsh.egress_decisions (
    egress_decision_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    egress_auth_id     uuid NOT NULL REFERENCES dsh.egress_authorizations(egress_auth_id) ON DELETE CASCADE,
    object_id          uuid NOT NULL,
    version_no         int NOT NULL,
    provider           text NOT NULL,
    input_digest       text NOT NULL,
    decision           text NOT NULL CHECK (decision IN ('ALLOW','DENY')),
    reason             text NOT NULL,
    created_at         timestamptz NOT NULL DEFAULT now()
);

-- ---------------------------------------------------------------------------
-- D12 转换
-- ---------------------------------------------------------------------------
CREATE TABLE dsh.transformation_runs (
    run_id        uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    object_id     uuid NOT NULL REFERENCES dsh.memory_objects(object_id) ON DELETE CASCADE,
    version_no    int NOT NULL,
    run_type      text NOT NULL CHECK (run_type IN
                   ('PARSE','NORMALIZE','EXTRACT','TAG','RELATE','DEDUPE','SUMMARIZE','COMPRESS','VALIDATE')),
    provider      text NOT NULL DEFAULT 'internal',
    status        text NOT NULL DEFAULT 'PENDING' CHECK (status IN ('PENDING','RUNNING','SUCCEEDED','FAILED')),
    input_digest  text NOT NULL,
    output_ref    text,
    error_code    text,
    requested_by  uuid REFERENCES dsh.principals(principal_id),
    created_at    timestamptz NOT NULL DEFAULT now(),
    finished_at   timestamptz
);

-- ---------------------------------------------------------------------------
-- D11 删除编排
-- ---------------------------------------------------------------------------
CREATE TABLE dsh.deletion_requests (
    request_id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    requester_principal_id uuid NOT NULL REFERENCES dsh.principals(principal_id),
    target_kind           text NOT NULL CHECK (target_kind IN ('OBJECT','SPACE')),
    target_id             uuid NOT NULL,
    reason                text,
    status                text NOT NULL DEFAULT 'REQUESTED' CHECK
                          (status IN ('REQUESTED','PLANNED','EXECUTING','COMPLETED','VERIFIED','REJECTED')),
    created_at            timestamptz NOT NULL DEFAULT now(),
    started_at            timestamptz,
    completed_at          timestamptz
);

CREATE TABLE dsh.deletion_plan_items (
    plan_item_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    request_id   uuid NOT NULL REFERENCES dsh.deletion_requests(request_id) ON DELETE CASCADE,
    action       text NOT NULL CHECK (action IN
                  ('TOMBSTONE_OBJECT','SCRUB_VERSIONS','PURGE_SEGMENTS','PURGE_EMBEDDINGS','ARCHIVE_SPACE','RECORD_AUDIT')),
    status       text NOT NULL DEFAULT 'PENDING' CHECK (status IN ('PENDING','DONE','FAILED')),
    executed_at  timestamptz
);

CREATE TABLE dsh.deletion_verifications (
    verification_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    request_id      uuid NOT NULL REFERENCES dsh.deletion_requests(request_id) ON DELETE CASCADE,
    result          text NOT NULL CHECK (result IN ('PASS','FAIL')),
    evidence        jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at      timestamptz NOT NULL DEFAULT now()
);

-- ---------------------------------------------------------------------------
-- D11 审计
-- ---------------------------------------------------------------------------
CREATE TABLE dsh.audit_events (
    event_id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    event_type         text NOT NULL,
    actor_principal_id uuid REFERENCES dsh.principals(principal_id),
    subject_kind       text NOT NULL,
    subject_id         uuid,
    payload            jsonb NOT NULL DEFAULT '{}'::jsonb,
    prev_hash          text,
    entry_hash         text NOT NULL,
    occurred_at        timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ix_audit_events_subject ON dsh.audit_events(subject_kind, subject_id);
CREATE INDEX ix_audit_events_time ON dsh.audit_events(occurred_at DESC);

-- ---------------------------------------------------------------------------
-- D6 检索（投影文档 / 分段 / 向量）
-- ---------------------------------------------------------------------------
CREATE TABLE dsh.retrieval_documents (
    document_id        uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    object_id          uuid NOT NULL REFERENCES dsh.memory_objects(object_id) ON DELETE CASCADE,
    version_no         int NOT NULL,
    space_id           uuid NOT NULL REFERENCES dsh.memory_spaces(space_id),
    owner_principal_id uuid NOT NULL REFERENCES dsh.principals(principal_id),
    content_text       text NOT NULL,
    embedding_model    text NOT NULL DEFAULT 'hash-bge-m3-1024',
    created_at         timestamptz NOT NULL DEFAULT now(),
    UNIQUE (object_id, version_no)
);

CREATE TABLE dsh.retrieval_segments (
    segment_id   uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    document_id  uuid NOT NULL REFERENCES dsh.retrieval_documents(document_id) ON DELETE CASCADE,
    object_id    uuid NOT NULL REFERENCES dsh.memory_objects(object_id) ON DELETE CASCADE,
    segment_no   int NOT NULL,
    content_text text NOT NULL,
    token_count  int NOT NULL DEFAULT 0,
    tsv          tsvector GENERATED ALWAYS AS (to_tsvector('simple', content_text)) STORED
);
CREATE INDEX ix_retrieval_segments_tsv ON dsh.retrieval_segments USING gin(tsv);
CREATE INDEX ix_retrieval_segments_object ON dsh.retrieval_segments(object_id);

CREATE TABLE dsh.embedding_records (
    embedding_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    segment_id   uuid NOT NULL REFERENCES dsh.retrieval_segments(segment_id) ON DELETE CASCADE,
    object_id    uuid NOT NULL REFERENCES dsh.memory_objects(object_id) ON DELETE CASCADE,
    model        text NOT NULL,
    dimension    int NOT NULL,
    vector       vector(1024) NOT NULL,
    created_at   timestamptz NOT NULL DEFAULT now(),
    UNIQUE (segment_id, model)
);
CREATE INDEX ix_embedding_vectors ON dsh.embedding_records
    USING hnsw (vector vector_cosine_ops);

-- ---------------------------------------------------------------------------
-- D13 多模态资源
-- ---------------------------------------------------------------------------
CREATE TABLE dsh.multimodal_assets (
    asset_id   uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    object_id  uuid NOT NULL REFERENCES dsh.memory_objects(object_id) ON DELETE CASCADE,
    bucket     text NOT NULL,
    object_key text NOT NULL,
    mime_type  text NOT NULL,
    byte_size  bigint NOT NULL CHECK (byte_size >= 0),
    sha256     text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);

-- ---------------------------------------------------------------------------
-- 异步基础设施（Outbox / Worker / 幂等）
-- ---------------------------------------------------------------------------
CREATE TABLE dsh.outbox_events (
    event_id       uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    event_type     text NOT NULL,
    aggregate_kind text NOT NULL,
    aggregate_id   uuid NOT NULL,
    payload        jsonb NOT NULL DEFAULT '{}'::jsonb,
    status         text NOT NULL DEFAULT 'PENDING' CHECK (status IN ('PENDING','PUBLISHED','FAILED')),
    attempts       int NOT NULL DEFAULT 0,
    max_attempts   int NOT NULL DEFAULT 5,
    next_attempt_at timestamptz NOT NULL DEFAULT now(),
    created_at     timestamptz NOT NULL DEFAULT now(),
    published_at   timestamptz,
    last_error     text
);
CREATE INDEX ix_outbox_pending ON dsh.outbox_events(status, next_attempt_at);

CREATE TABLE dsh.worker_jobs (
    job_id       uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    job_kind     text NOT NULL,
    payload      jsonb NOT NULL DEFAULT '{}'::jsonb,
    status       text NOT NULL DEFAULT 'QUEUED' CHECK (status IN ('QUEUED','LEASED','DONE','FAILED')),
    lease_owner  text,
    lease_expires_at timestamptz,
    attempts     int NOT NULL DEFAULT 0,
    created_at   timestamptz NOT NULL DEFAULT now(),
    updated_at   timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE dsh.idempotency_records (
    principal_id        uuid NOT NULL,
    idempotency_key     text NOT NULL,
    request_fingerprint text NOT NULL,
    response            jsonb,
    created_at          timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (principal_id, idempotency_key)
);

-- ---------------------------------------------------------------------------
-- 权限判定函数（SECURITY DEFINER + 固定 search_path，避免 RLS 递归）
-- ---------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION dsh.current_principal() RETURNS uuid
LANGUAGE sql VOLATILE
AS $$ SELECT nullif(current_setting('app.principal_id', true), '')::uuid $$;

CREATE OR REPLACE FUNCTION dsh.has_grant(p_kind text, p_id uuid, p_perm text) RETURNS boolean
LANGUAGE sql SECURITY DEFINER SET search_path = dsh, pg_temp
AS $$
    SELECT EXISTS (
        SELECT 1
        FROM dsh.share_grants g
        WHERE g.resource_kind = p_kind
          AND g.resource_id = p_id
          AND g.grantee_principal_id = dsh.current_principal()
          AND g.status = 'ACTIVE'
          AND (g.expires_at IS NULL OR g.expires_at > now())
          AND (p_perm = ANY (g.permissions) OR 'ADMIN' = ANY (g.permissions))
    )
$$;

CREATE OR REPLACE FUNCTION dsh.can_read_space(p_space uuid) RETURNS boolean
LANGUAGE sql SECURITY DEFINER SET search_path = dsh, pg_temp
AS $$
    SELECT EXISTS (
        SELECT 1
        FROM dsh.memory_spaces s
        WHERE s.space_id = p_space
          AND s.status <> 'DELETED'
          AND (
              s.owner_principal_id = dsh.current_principal()
              OR s.space_type = 'ORGANIZATION'
              OR EXISTS (
                  SELECT 1 FROM dsh.space_memberships m
                  WHERE m.space_id = s.space_id
                    AND m.principal_id = dsh.current_principal()
              )
              OR dsh.has_grant('SPACE', s.space_id, 'READ')
          )
    )
$$;

CREATE OR REPLACE FUNCTION dsh.can_write_space(p_space uuid) RETURNS boolean
LANGUAGE sql SECURITY DEFINER SET search_path = dsh, pg_temp
AS $$
    SELECT EXISTS (
        SELECT 1
        FROM dsh.memory_spaces s
        WHERE s.space_id = p_space
          AND s.status = 'ACTIVE'
          AND (
              s.owner_principal_id = dsh.current_principal()
              OR EXISTS (
                  SELECT 1 FROM dsh.space_memberships m
                  WHERE m.space_id = s.space_id
                    AND m.principal_id = dsh.current_principal()
                    AND m.role IN ('OWNER','ADMIN','EDITOR')
              )
              OR dsh.has_grant('SPACE', s.space_id, 'WRITE')
          )
    )
$$;

CREATE OR REPLACE FUNCTION dsh.can_admin_space(p_space uuid) RETURNS boolean
LANGUAGE sql SECURITY DEFINER SET search_path = dsh, pg_temp
AS $$
    SELECT EXISTS (
        SELECT 1
        FROM dsh.memory_spaces s
        WHERE s.space_id = p_space
          AND (
              s.owner_principal_id = dsh.current_principal()
              OR EXISTS (
                  SELECT 1 FROM dsh.space_memberships m
                  WHERE m.space_id = s.space_id
                    AND m.principal_id = dsh.current_principal()
                    AND m.role IN ('OWNER','ADMIN')
              )
              OR dsh.has_grant('SPACE', s.space_id, 'ADMIN')
          )
    )
$$;

CREATE OR REPLACE FUNCTION dsh.can_read_object(p_object uuid) RETURNS boolean
LANGUAGE sql SECURITY DEFINER SET search_path = dsh, pg_temp
AS $$
    SELECT EXISTS (
        SELECT 1
        FROM dsh.memory_objects o
        WHERE o.object_id = p_object
          AND o.status <> 'PURGED'
          AND (
              o.owner_principal_id = dsh.current_principal()
              OR dsh.can_read_space(o.space_id)
              OR dsh.has_grant('OBJECT', o.object_id, 'READ')
          )
    )
$$;

CREATE OR REPLACE FUNCTION dsh.can_write_object(p_object uuid) RETURNS boolean
LANGUAGE sql SECURITY DEFINER SET search_path = dsh, pg_temp
AS $$
    SELECT EXISTS (
        SELECT 1
        FROM dsh.memory_objects o
        WHERE o.object_id = p_object
          AND o.status IN ('ACTIVE','ARCHIVED')
          AND (
              o.owner_principal_id = dsh.current_principal()
              OR dsh.can_write_space(o.space_id)
              OR dsh.has_grant('OBJECT', o.object_id, 'WRITE')
          )
    )
$$;

CREATE OR REPLACE FUNCTION dsh.can_admin_object(p_object uuid) RETURNS boolean
LANGUAGE sql SECURITY DEFINER SET search_path = dsh, pg_temp
AS $$
    SELECT EXISTS (
        SELECT 1
        FROM dsh.memory_objects o
        WHERE o.object_id = p_object
          AND (
              o.owner_principal_id = dsh.current_principal()
              OR dsh.can_admin_space(o.space_id)
              OR dsh.has_grant('OBJECT', o.object_id, 'ADMIN')
          )
    )
$$;

-- 归档空间写闸门：不依赖应用层判断
CREATE OR REPLACE FUNCTION dsh.assert_space_active() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = dsh, pg_temp
AS $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM dsh.memory_spaces s
        WHERE s.space_id = NEW.space_id AND s.status = 'ACTIVE'
    ) THEN
        RAISE EXCEPTION 'space is not active' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER trg_memory_objects_space_active
BEFORE INSERT OR UPDATE OF space_id ON dsh.memory_objects
FOR EACH ROW EXECUTE FUNCTION dsh.assert_space_active();

-- ---------------------------------------------------------------------------
-- RLS：记忆对象及派生数据
-- ---------------------------------------------------------------------------
ALTER TABLE dsh.memory_spaces ENABLE ROW LEVEL SECURITY;
ALTER TABLE dsh.memory_spaces FORCE ROW LEVEL SECURITY;
CREATE POLICY memory_spaces_read ON dsh.memory_spaces
    FOR SELECT USING (owner_principal_id = dsh.current_principal() OR dsh.can_read_space(space_id));
CREATE POLICY memory_spaces_insert ON dsh.memory_spaces
    FOR INSERT WITH CHECK (owner_principal_id = dsh.current_principal());
CREATE POLICY memory_spaces_update ON dsh.memory_spaces
    FOR UPDATE USING (dsh.can_admin_space(space_id)) WITH CHECK (dsh.can_admin_space(space_id));

ALTER TABLE dsh.space_memberships ENABLE ROW LEVEL SECURITY;
ALTER TABLE dsh.space_memberships FORCE ROW LEVEL SECURITY;
CREATE POLICY space_memberships_read ON dsh.space_memberships
    FOR SELECT USING (dsh.can_read_space(space_id));
CREATE POLICY space_memberships_write ON dsh.space_memberships
    FOR INSERT WITH CHECK (dsh.can_admin_space(space_id));
CREATE POLICY space_memberships_delete ON dsh.space_memberships
    FOR DELETE USING (dsh.can_admin_space(space_id));
CREATE POLICY space_memberships_update ON dsh.space_memberships
    FOR UPDATE USING (dsh.can_admin_space(space_id)) WITH CHECK (dsh.can_admin_space(space_id));

ALTER TABLE dsh.memory_objects ENABLE ROW LEVEL SECURITY;
ALTER TABLE dsh.memory_objects FORCE ROW LEVEL SECURITY;
CREATE POLICY memory_objects_read ON dsh.memory_objects
    FOR SELECT USING (owner_principal_id = dsh.current_principal() OR dsh.can_read_object(object_id));
CREATE POLICY memory_objects_insert ON dsh.memory_objects
    FOR INSERT WITH CHECK (dsh.can_write_space(space_id));
CREATE POLICY memory_objects_update ON dsh.memory_objects
    FOR UPDATE USING (dsh.can_write_object(object_id)) WITH CHECK (dsh.can_write_object(object_id));

ALTER TABLE dsh.memory_object_versions ENABLE ROW LEVEL SECURITY;
ALTER TABLE dsh.memory_object_versions FORCE ROW LEVEL SECURITY;
CREATE POLICY versions_read ON dsh.memory_object_versions
    FOR SELECT USING (dsh.can_read_object(object_id));
CREATE POLICY versions_insert ON dsh.memory_object_versions
    FOR INSERT WITH CHECK (dsh.can_write_object(object_id));
CREATE POLICY versions_update ON dsh.memory_object_versions
    FOR UPDATE USING (dsh.can_admin_object(object_id)) WITH CHECK (dsh.can_admin_object(object_id));

ALTER TABLE dsh.memory_object_states ENABLE ROW LEVEL SECURITY;
ALTER TABLE dsh.memory_object_states FORCE ROW LEVEL SECURITY;
CREATE POLICY states_read ON dsh.memory_object_states
    FOR SELECT USING (dsh.can_read_object(object_id));
CREATE POLICY states_insert ON dsh.memory_object_states
    FOR INSERT WITH CHECK (dsh.can_write_object(object_id));

ALTER TABLE dsh.memory_relations ENABLE ROW LEVEL SECURITY;
ALTER TABLE dsh.memory_relations FORCE ROW LEVEL SECURITY;
CREATE POLICY relations_read ON dsh.memory_relations
    FOR SELECT USING (dsh.can_read_object(from_object_id) AND dsh.can_read_object(to_object_id));
CREATE POLICY relations_insert ON dsh.memory_relations
    FOR INSERT WITH CHECK (dsh.can_write_object(from_object_id));
CREATE POLICY relations_update ON dsh.memory_relations
    FOR UPDATE USING (dsh.can_admin_object(from_object_id)) WITH CHECK (dsh.can_admin_object(from_object_id));

ALTER TABLE dsh.provenance_records ENABLE ROW LEVEL SECURITY;
ALTER TABLE dsh.provenance_records FORCE ROW LEVEL SECURITY;
CREATE POLICY provenance_read ON dsh.provenance_records
    FOR SELECT USING (dsh.can_read_object(object_id));
CREATE POLICY provenance_insert ON dsh.provenance_records
    FOR INSERT WITH CHECK (dsh.can_write_object(object_id));

ALTER TABLE dsh.share_grants ENABLE ROW LEVEL SECURITY;
ALTER TABLE dsh.share_grants FORCE ROW LEVEL SECURITY;
CREATE POLICY grants_read ON dsh.share_grants FOR SELECT USING (
    grantor_principal_id = dsh.current_principal()
    OR grantee_principal_id = dsh.current_principal()
    OR (resource_kind = 'SPACE' AND dsh.can_admin_space(resource_id))
    OR (resource_kind = 'OBJECT' AND dsh.can_admin_object(resource_id))
);
CREATE POLICY grants_insert ON dsh.share_grants FOR INSERT WITH CHECK (
    grantor_principal_id = dsh.current_principal()
    AND ((resource_kind = 'SPACE' AND dsh.can_admin_space(resource_id))
         OR (resource_kind = 'OBJECT' AND dsh.can_admin_object(resource_id)))
);
CREATE POLICY grants_update ON dsh.share_grants FOR UPDATE USING (
    grantor_principal_id = dsh.current_principal()
) WITH CHECK (grantor_principal_id = dsh.current_principal());

ALTER TABLE dsh.access_decisions ENABLE ROW LEVEL SECURITY;
ALTER TABLE dsh.access_decisions FORCE ROW LEVEL SECURITY;
CREATE POLICY decisions_read ON dsh.access_decisions
    FOR SELECT USING (principal_id = dsh.current_principal());
CREATE POLICY decisions_insert ON dsh.access_decisions
    FOR INSERT WITH CHECK (principal_id = dsh.current_principal());

ALTER TABLE dsh.access_deliveries ENABLE ROW LEVEL SECURITY;
ALTER TABLE dsh.access_deliveries FORCE ROW LEVEL SECURITY;
CREATE POLICY deliveries_read ON dsh.access_deliveries FOR SELECT USING (
    EXISTS (SELECT 1 FROM dsh.access_decisions d
            WHERE d.decision_id = access_deliveries.decision_id
              AND d.principal_id = dsh.current_principal())
);
CREATE POLICY deliveries_insert ON dsh.access_deliveries FOR INSERT WITH CHECK (
    EXISTS (SELECT 1 FROM dsh.access_decisions d
            WHERE d.decision_id = access_deliveries.decision_id
              AND d.principal_id = dsh.current_principal())
);

ALTER TABLE dsh.egress_authorizations ENABLE ROW LEVEL SECURITY;
ALTER TABLE dsh.egress_authorizations FORCE ROW LEVEL SECURITY;
CREATE POLICY egress_auth_read ON dsh.egress_authorizations
    FOR SELECT USING (principal_id = dsh.current_principal());
CREATE POLICY egress_auth_write ON dsh.egress_authorizations
    FOR INSERT WITH CHECK (principal_id = dsh.current_principal());
CREATE POLICY egress_auth_update ON dsh.egress_authorizations
    FOR UPDATE USING (principal_id = dsh.current_principal())
    WITH CHECK (principal_id = dsh.current_principal());

ALTER TABLE dsh.egress_decisions ENABLE ROW LEVEL SECURITY;
ALTER TABLE dsh.egress_decisions FORCE ROW LEVEL SECURITY;
CREATE POLICY egress_decisions_read ON dsh.egress_decisions FOR SELECT USING (
    EXISTS (SELECT 1 FROM dsh.egress_authorizations a
            WHERE a.egress_auth_id = egress_decisions.egress_auth_id
              AND a.principal_id = dsh.current_principal())
);
CREATE POLICY egress_decisions_insert ON dsh.egress_decisions FOR INSERT WITH CHECK (
    EXISTS (SELECT 1 FROM dsh.egress_authorizations a
            WHERE a.egress_auth_id = egress_decisions.egress_auth_id
              AND a.principal_id = dsh.current_principal())
);

ALTER TABLE dsh.retrieval_documents ENABLE ROW LEVEL SECURITY;
ALTER TABLE dsh.retrieval_documents FORCE ROW LEVEL SECURITY;
CREATE POLICY documents_read ON dsh.retrieval_documents
    FOR SELECT USING (dsh.can_read_object(object_id));
CREATE POLICY documents_write ON dsh.retrieval_documents
    FOR INSERT WITH CHECK (dsh.can_write_object(object_id));
CREATE POLICY documents_update ON dsh.retrieval_documents
    FOR UPDATE USING (dsh.can_admin_object(object_id)) WITH CHECK (dsh.can_admin_object(object_id));
CREATE POLICY documents_delete ON dsh.retrieval_documents
    FOR DELETE USING (dsh.can_admin_object(object_id));

ALTER TABLE dsh.retrieval_segments ENABLE ROW LEVEL SECURITY;
ALTER TABLE dsh.retrieval_segments FORCE ROW LEVEL SECURITY;
CREATE POLICY segments_read ON dsh.retrieval_segments
    FOR SELECT USING (dsh.can_read_object(object_id));
CREATE POLICY segments_write ON dsh.retrieval_segments
    FOR INSERT WITH CHECK (dsh.can_write_object(object_id));
CREATE POLICY segments_delete ON dsh.retrieval_segments
    FOR DELETE USING (dsh.can_admin_object(object_id));

ALTER TABLE dsh.embedding_records ENABLE ROW LEVEL SECURITY;
ALTER TABLE dsh.embedding_records FORCE ROW LEVEL SECURITY;
CREATE POLICY embeddings_read ON dsh.embedding_records
    FOR SELECT USING (dsh.can_read_object(object_id));
CREATE POLICY embeddings_write ON dsh.embedding_records
    FOR INSERT WITH CHECK (dsh.can_write_object(object_id));
CREATE POLICY embeddings_delete ON dsh.embedding_records
    FOR DELETE USING (dsh.can_admin_object(object_id));

ALTER TABLE dsh.multimodal_assets ENABLE ROW LEVEL SECURITY;
ALTER TABLE dsh.multimodal_assets FORCE ROW LEVEL SECURITY;
CREATE POLICY assets_read ON dsh.multimodal_assets
    FOR SELECT USING (dsh.can_read_object(object_id));
CREATE POLICY assets_write ON dsh.multimodal_assets
    FOR INSERT WITH CHECK (dsh.can_write_object(object_id));

ALTER TABLE dsh.transformation_runs ENABLE ROW LEVEL SECURITY;
ALTER TABLE dsh.transformation_runs FORCE ROW LEVEL SECURITY;
CREATE POLICY transformations_read ON dsh.transformation_runs
    FOR SELECT USING (dsh.can_read_object(object_id));
CREATE POLICY transformations_write ON dsh.transformation_runs
    FOR INSERT WITH CHECK (dsh.can_write_object(object_id));
CREATE POLICY transformations_update ON dsh.transformation_runs
    FOR UPDATE USING (dsh.can_write_object(object_id)) WITH CHECK (dsh.can_write_object(object_id));

ALTER TABLE dsh.deletion_requests ENABLE ROW LEVEL SECURITY;
ALTER TABLE dsh.deletion_requests FORCE ROW LEVEL SECURITY;
CREATE POLICY deletions_read ON dsh.deletion_requests
    FOR SELECT USING (requester_principal_id = dsh.current_principal());
CREATE POLICY deletions_insert ON dsh.deletion_requests
    FOR INSERT WITH CHECK (requester_principal_id = dsh.current_principal());
CREATE POLICY deletions_update ON dsh.deletion_requests
    FOR UPDATE USING (requester_principal_id = dsh.current_principal())
    WITH CHECK (requester_principal_id = dsh.current_principal());

ALTER TABLE dsh.deletion_plan_items ENABLE ROW LEVEL SECURITY;
ALTER TABLE dsh.deletion_plan_items FORCE ROW LEVEL SECURITY;
CREATE POLICY deletion_items_all ON dsh.deletion_plan_items USING (
    EXISTS (SELECT 1 FROM dsh.deletion_requests r
            WHERE r.request_id = deletion_plan_items.request_id
              AND r.requester_principal_id = dsh.current_principal())
) WITH CHECK (
    EXISTS (SELECT 1 FROM dsh.deletion_requests r
            WHERE r.request_id = deletion_plan_items.request_id
              AND r.requester_principal_id = dsh.current_principal())
);

ALTER TABLE dsh.deletion_verifications ENABLE ROW LEVEL SECURITY;
ALTER TABLE dsh.deletion_verifications FORCE ROW LEVEL SECURITY;
CREATE POLICY deletion_verifications_all ON dsh.deletion_verifications USING (
    EXISTS (SELECT 1 FROM dsh.deletion_requests r
            WHERE r.request_id = deletion_verifications.request_id
              AND r.requester_principal_id = dsh.current_principal())
) WITH CHECK (
    EXISTS (SELECT 1 FROM dsh.deletion_requests r
            WHERE r.request_id = deletion_verifications.request_id
              AND r.requester_principal_id = dsh.current_principal())
);

-- ---------------------------------------------------------------------------
-- 检索：向量召回函数（search_path 显式包含 public 以解析 vector 操作符）
-- ---------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION dsh.search_vectors(p_vector vector, p_limit int)
RETURNS TABLE (
    segment_id uuid,
    document_id uuid,
    object_id uuid,
    content_text text,
    score double precision
)
LANGUAGE sql STABLE SET search_path = dsh, public, pg_temp
AS $$
    SELECT e.segment_id,
           s.document_id,
           s.object_id,
           s.content_text,
           1 - (e.vector <=> p_vector) AS score
    FROM dsh.embedding_records e
    JOIN dsh.retrieval_segments s ON s.segment_id = e.segment_id
    ORDER BY e.vector <=> p_vector
    LIMIT p_limit
$$;

-- ---------------------------------------------------------------------------
-- 授权
-- ---------------------------------------------------------------------------
GRANT USAGE ON SCHEMA dsh TO dsh_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA dsh TO dsh_app;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA dsh TO dsh_app;
GRANT EXECUTE ON ALL FUNCTIONS IN SCHEMA dsh TO dsh_app;
ALTER DEFAULT PRIVILEGES IN SCHEMA dsh
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO dsh_app;
ALTER DEFAULT PRIVILEGES IN SCHEMA dsh
    GRANT EXECUTE ON FUNCTIONS TO dsh_app;

-- 审计表追加写：撤销更新与删除权限
REVOKE UPDATE, DELETE ON dsh.audit_events FROM dsh_app;
