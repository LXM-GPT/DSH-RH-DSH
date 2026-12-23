-- =============================================================================
-- Picko · AI Agent 项目协作平台基线 Schema（PostgreSQL 16）
-- 覆盖 P1 用户 / P2 Provider / P3 接入端点 / P4 Agent 身份 /
--      P5 能力 / P6 项目 / P7 团队与 Leader / P8 任务 / P9 编排 /
--      P10 协作事件 / P11 工具 / P12 Workspace / P13 成果 /
--      P14 治理 / P15 审核 / P16 权限 / P17 监控 / P18 DSH 集成
-- =============================================================================

CREATE SCHEMA IF NOT EXISTS picko;

CREATE TABLE picko.users (
    user_id       uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    email         text NOT NULL,
    display_name  text NOT NULL,
    password_hash text NOT NULL,
    status        text NOT NULL DEFAULT 'ACTIVE' CHECK (status IN ('ACTIVE','DISABLED')),
    created_at    timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX ux_users_email ON picko.users(lower(email));

CREATE TABLE picko.refresh_tokens (
    token_id     uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id      uuid NOT NULL REFERENCES picko.users(user_id) ON DELETE CASCADE,
    token_hash   text NOT NULL UNIQUE,
    expires_at   timestamptz NOT NULL,
    revoked_at   timestamptz,
    created_at   timestamptz NOT NULL DEFAULT now()
);

-- P2 Provider / P3 接入端点
CREATE TABLE picko.providers (
    provider_id     uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_user_id   uuid NOT NULL REFERENCES picko.users(user_id) ON DELETE CASCADE,
    name            text NOT NULL,
    kind            text NOT NULL CHECK (kind IN ('MODEL_API','WEB_AI','AGENT_RUNTIME','DESKTOP_APP','EXTERNAL_AGENT')),
    adapter         text NOT NULL,
    base_url        text,
    api_key_cipher  text,
    status          text NOT NULL DEFAULT 'ACTIVE' CHECK (status IN ('ACTIVE','DISABLED')),
    last_verified_at timestamptz,
    created_at      timestamptz NOT NULL DEFAULT now(),
    UNIQUE (owner_user_id, name)
);

CREATE TABLE picko.provider_capabilities (
    provider_id uuid NOT NULL REFERENCES picko.providers(provider_id) ON DELETE CASCADE,
    capability  text NOT NULL,
    level       text NOT NULL DEFAULT 'STANDARD' CHECK (level IN ('BASIC','STANDARD','ADVANCED')),
    PRIMARY KEY (provider_id, capability)
);

-- P4/P5 Agent 身份与能力
CREATE TABLE picko.agents (
    agent_id        uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_user_id   uuid NOT NULL REFERENCES picko.users(user_id) ON DELETE CASCADE,
    name            text NOT NULL,
    persona         text,
    description     text,
    status          text NOT NULL DEFAULT 'ACTIVE' CHECK (status IN ('ACTIVE','DISABLED')),
    runtime_kind    text,
    provider_id     uuid REFERENCES picko.providers(provider_id),
    model_name      text,
    endpoint_kind   text CHECK (endpoint_kind IN ('MODEL_API','WEB_AI','AGENT_RUNTIME','DESKTOP_APP','EXTERNAL_AGENT')),
    capability_tags text[] NOT NULL DEFAULT ARRAY[]::text[],
    success_count   int NOT NULL DEFAULT 0,
    failure_count   int NOT NULL DEFAULT 0,
    created_at      timestamptz NOT NULL DEFAULT now(),
    UNIQUE (owner_user_id, name)
);

CREATE TABLE picko.agent_capabilities (
    agent_id   uuid NOT NULL REFERENCES picko.agents(agent_id) ON DELETE CASCADE,
    capability text NOT NULL,
    level      text NOT NULL DEFAULT 'STANDARD' CHECK (level IN ('BASIC','STANDARD','ADVANCED')),
    PRIMARY KEY (agent_id, capability)
);

CREATE TABLE picko.agent_endpoints (
    endpoint_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    agent_id    uuid NOT NULL REFERENCES picko.agents(agent_id) ON DELETE CASCADE,
    kind        text NOT NULL CHECK (kind IN ('MODEL_API','WEB_AI','AGENT_RUNTIME','DESKTOP_APP','EXTERNAL_AGENT')),
    address     text NOT NULL,
    auth_mode   text NOT NULL DEFAULT 'TOKEN',
    status      text NOT NULL DEFAULT 'ACTIVE' CHECK (status IN ('ACTIVE','OFFLINE')),
    last_seen_at timestamptz,
    created_at  timestamptz NOT NULL DEFAULT now()
);

-- P6 项目 / P7 团队
CREATE TABLE picko.projects (
    project_id       uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_user_id    uuid NOT NULL REFERENCES picko.users(user_id),
    name             text NOT NULL,
    goal             text NOT NULL,
    constraints      text,
    success_criteria text,
    status           text NOT NULL DEFAULT 'ACTIVE'
                     CHECK (status IN ('DRAFT','ACTIVE','PAUSED','ARCHIVED','TERMINATED')),
    leader_agent_id  uuid REFERENCES picko.agents(agent_id),
    created_at       timestamptz NOT NULL DEFAULT now(),
    updated_at       timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE picko.project_members (
    project_id  uuid NOT NULL REFERENCES picko.projects(project_id) ON DELETE CASCADE,
    member_kind text NOT NULL CHECK (member_kind IN ('USER','AGENT')),
    member_id   uuid NOT NULL,
    role        text NOT NULL CHECK (role IN ('OWNER','LEADER','REVIEWER','VERIFIER','MEMBER')),
    joined_at   timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (project_id, member_kind, member_id)
);

-- P8 任务 / P9 编排
CREATE TABLE picko.tasks (
    task_id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id          uuid NOT NULL REFERENCES picko.projects(project_id) ON DELETE CASCADE,
    parent_task_id      uuid REFERENCES picko.tasks(task_id) ON DELETE CASCADE,
    title               text NOT NULL,
    description         text,
    acceptance_criteria text,
    priority            int NOT NULL DEFAULT 3 CHECK (priority BETWEEN 1 AND 5),
    status              text NOT NULL DEFAULT 'BACKLOG'
                        CHECK (status IN ('BACKLOG','READY','ASSIGNED','IN_PROGRESS','REVIEW','DONE','FAILED','CANCELLED')),
    assignee_kind       text CHECK (assignee_kind IN ('USER','AGENT')),
    assignee_id         uuid,
    risk_level          text NOT NULL DEFAULT 'LOW' CHECK (risk_level IN ('LOW','MEDIUM','HIGH')),
    created_at          timestamptz NOT NULL DEFAULT now(),
    updated_at          timestamptz NOT NULL DEFAULT now(),
    completed_at        timestamptz
);
CREATE INDEX ix_tasks_project ON picko.tasks(project_id, status);

CREATE TABLE picko.task_dependencies (
    task_id            uuid NOT NULL REFERENCES picko.tasks(task_id) ON DELETE CASCADE,
    depends_on_task_id uuid NOT NULL REFERENCES picko.tasks(task_id) ON DELETE CASCADE,
    PRIMARY KEY (task_id, depends_on_task_id),
    CONSTRAINT ck_task_dep_not_self CHECK (task_id <> depends_on_task_id)
);

CREATE TABLE picko.task_events (
    event_id   uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    task_id    uuid NOT NULL REFERENCES picko.tasks(task_id) ON DELETE CASCADE,
    event_type text NOT NULL,
    actor_kind text NOT NULL CHECK (actor_kind IN ('USER','AGENT','SYSTEM')),
    actor_id   uuid,
    payload    jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at timestamptz NOT NULL DEFAULT now()
);

-- P10 协作事件（Agent 间委派/交付/讨论）
CREATE TABLE picko.collaboration_events (
    event_id       uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id     uuid NOT NULL REFERENCES picko.projects(project_id) ON DELETE CASCADE,
    task_id        uuid REFERENCES picko.tasks(task_id) ON DELETE CASCADE,
    event_type     text NOT NULL CHECK (event_type IN
                    ('DELEGATION','MESSAGE','DELIVERY','CONTEXT_SHARE','DISCUSSION','CONFLICT','INTEGRATION')),
    from_agent_id  uuid REFERENCES picko.agents(agent_id),
    to_agent_id    uuid REFERENCES picko.agents(agent_id),
    payload        jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at     timestamptz NOT NULL DEFAULT now()
);

-- P14 治理
CREATE TABLE picko.leader_decisions (
    decision_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id  uuid NOT NULL REFERENCES picko.projects(project_id) ON DELETE CASCADE,
    agent_id    uuid REFERENCES picko.agents(agent_id),
    topic       text NOT NULL,
    proposal    text NOT NULL,
    rationale   text,
    risk_level  text NOT NULL DEFAULT 'LOW' CHECK (risk_level IN ('LOW','MEDIUM','HIGH')),
    status      text NOT NULL DEFAULT 'PROPOSED'
                CHECK (status IN ('PROPOSED','APPROVED','REJECTED','PENDING_USER')),
    decided_by  text,
    created_at  timestamptz NOT NULL DEFAULT now(),
    decided_at  timestamptz
);

CREATE TABLE picko.approval_requests (
    approval_id  uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id   uuid NOT NULL REFERENCES picko.projects(project_id) ON DELETE CASCADE,
    subject_kind text NOT NULL CHECK (subject_kind IN ('DECISION','TASK','ARTIFACT')),
    subject_id   uuid NOT NULL,
    requested_by text NOT NULL DEFAULT 'SYSTEM',
    reason       text,
    status       text NOT NULL DEFAULT 'PENDING' CHECK (status IN ('PENDING','APPROVED','REJECTED')),
    decided_by   uuid REFERENCES picko.users(user_id),
    created_at   timestamptz NOT NULL DEFAULT now(),
    decided_at   timestamptz
);

-- P11 工具
CREATE TABLE picko.tools (
    tool_id      uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_user_id uuid NOT NULL REFERENCES picko.users(user_id),
    name         text NOT NULL,
    kind         text NOT NULL CHECK (kind IN ('MCP','HTTP','LOCAL')),
    description  text,
    input_schema jsonb NOT NULL DEFAULT '{}'::jsonb,
    version      text NOT NULL DEFAULT 'v1',
    status       text NOT NULL DEFAULT 'ACTIVE' CHECK (status IN ('ACTIVE','DISABLED')),
    created_at   timestamptz NOT NULL DEFAULT now(),
    UNIQUE (owner_user_id, name)
);

CREATE TABLE picko.tool_grants (
    tool_grant_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tool_id       uuid NOT NULL REFERENCES picko.tools(tool_id) ON DELETE CASCADE,
    agent_id      uuid NOT NULL REFERENCES picko.agents(agent_id) ON DELETE CASCADE,
    permissions   text[] NOT NULL DEFAULT ARRAY['INVOKE']::text[],
    status        text NOT NULL DEFAULT 'ACTIVE' CHECK (status IN ('ACTIVE','REVOKED')),
    created_at    timestamptz NOT NULL DEFAULT now(),
    UNIQUE (tool_id, agent_id)
);

CREATE TABLE picko.tool_invocations (
    invocation_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tool_id       uuid NOT NULL REFERENCES picko.tools(tool_id) ON DELETE CASCADE,
    agent_id      uuid REFERENCES picko.agents(agent_id),
    task_id       uuid REFERENCES picko.tasks(task_id),
    status        text NOT NULL CHECK (status IN ('SUCCEEDED','FAILED','DENIED')),
    input_digest  text,
    output_digest text,
    error_code    text,
    created_at    timestamptz NOT NULL DEFAULT now()
);

-- P12 Workspace / P13 成果
CREATE TABLE picko.workspaces (
    workspace_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id   uuid NOT NULL REFERENCES picko.projects(project_id) ON DELETE CASCADE,
    name         text NOT NULL,
    status       text NOT NULL DEFAULT 'ACTIVE' CHECK (status IN ('ACTIVE','ARCHIVED')),
    created_at   timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE picko.workspace_files (
    file_id      uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    workspace_id uuid NOT NULL REFERENCES picko.workspaces(workspace_id) ON DELETE CASCADE,
    path         text NOT NULL,
    sha256       text NOT NULL,
    byte_size    bigint NOT NULL DEFAULT 0,
    version      int NOT NULL DEFAULT 1,
    updated_at   timestamptz NOT NULL DEFAULT now(),
    UNIQUE (workspace_id, path)
);

CREATE TABLE picko.artifacts (
    artifact_id      uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id       uuid NOT NULL REFERENCES picko.projects(project_id) ON DELETE CASCADE,
    task_id          uuid REFERENCES picko.tasks(task_id) ON DELETE SET NULL,
    workspace_id     uuid REFERENCES picko.workspaces(workspace_id) ON DELETE SET NULL,
    kind             text NOT NULL CHECK (kind IN ('CODE','DOCUMENT','DESIGN','DATASET','REPORT','OTHER')),
    title            text NOT NULL,
    uri              text NOT NULL,
    sha256           text,
    status           text NOT NULL DEFAULT 'SUBMITTED'
                     CHECK (status IN ('SUBMITTED','IN_REVIEW','ACCEPTED','REJECTED')),
    submitted_by_kind text NOT NULL CHECK (submitted_by_kind IN ('USER','AGENT')),
    submitted_by_id   uuid NOT NULL,
    created_at       timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE picko.artifact_reviews (
    review_id    uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    artifact_id  uuid NOT NULL REFERENCES picko.artifacts(artifact_id) ON DELETE CASCADE,
    reviewer_kind text NOT NULL CHECK (reviewer_kind IN ('USER','AGENT')),
    reviewer_id  uuid NOT NULL,
    verdict      text NOT NULL CHECK (verdict IN ('ACCEPT','REJECT','REQUEST_CHANGES')),
    comments     text,
    created_at   timestamptz NOT NULL DEFAULT now()
);

-- P17 执行监控
CREATE TABLE picko.execution_events (
    event_id     uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id   uuid NOT NULL REFERENCES picko.projects(project_id) ON DELETE CASCADE,
    subject_kind text NOT NULL,
    subject_id   uuid,
    event_type   text NOT NULL,
    payload      jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at   timestamptz NOT NULL DEFAULT now()
);

-- P18 DSH 记忆集成
CREATE TABLE picko.dsh_links (
    link_id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    agent_id         uuid NOT NULL REFERENCES picko.agents(agent_id) ON DELETE CASCADE,
    dsh_principal_id uuid NOT NULL,
    dsh_space_id     uuid,
    status           text NOT NULL DEFAULT 'ACTIVE' CHECK (status IN ('ACTIVE','DISABLED')),
    created_at       timestamptz NOT NULL DEFAULT now(),
    UNIQUE (agent_id, dsh_principal_id)
);

GRANT USAGE ON SCHEMA picko TO dsh_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA picko TO dsh_app;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA picko TO dsh_app;
ALTER DEFAULT PRIVILEGES IN SCHEMA picko
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO dsh_app;
