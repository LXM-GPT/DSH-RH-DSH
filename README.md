# DSH-RH 可运行工程

DSH（Dynamic Semantic Hub，记忆基础设施）与 Picko（AI Agent 项目协作平台）的单仓多包实现。
需求基线：`../docx/DSH-RH整体功能清单.md`（DSH D1–D16、Picko P1–P18、共同能力 C1–C4）与 `../docx/DSH-RH技术选型.md`。

## 组成

| 路径 | 说明 |
| --- | --- |
| `apps/dsh-api` | DSH 后端：FastAPI + 原生 SQL + Alembic，schema `dsh`，FORCE RLS |
| `apps/picko-api` | Picko 后端：FastAPI + Alembic，schema `picko`，项目成员鉴权 |
| `apps/dsh-web` | DSH 控制台（Next.js 15）：记忆、图谱、集合、问答、空间、检索、权限、审计、Agent |
| `apps/picko-web` | Picko 控制台（Next.js 15）：项目、任务、编排、治理、Agent/工具 |
| `packages/contracts` | OpenAPI 快照（`openapi/dsh.json`、`openapi/picko.json`） |
| `packages/dsh-sdk-python` | DSH Python SDK（记忆 CRUD、检索、附件、MCP 工具调用） |
| `deploy/dsh` | DSH 自部署 Compose：Postgres(pgvector) + DSH-API + DSH-Web，可选 GPU vLLM |
| `infra/compose` | 本机开发基础设施：Postgres(pgvector)/Redis/RabbitMQ/MinIO/Temporal/OTel 编排 |
| `scripts` | `dev.ps1` 一键启动、`seed_demo.py` 演示数据、`export_openapi.ps1` 合同导出 |

## Docker Compose 自部署（仅 DSH）

只包含 **DSH**（`dsh-web` + `dsh-api` + `postgres`，可选 `vllm`），不包含尚未完成的 Picko，也不会启动 Picko 服务。新数据卷首次启动是空库，**不会写入演示账号或测试数据**。

前置：Docker Desktop（含 Compose v2，首次构建需要能访问镜像源/npm/PyPI）。不需要本机安装 Python、Node 或 pnpm。

```powershell
cd deploy\dsh
powershell -ExecutionPolicy Bypass -File init-env.ps1   # 生成 .env 和随机凭据；已存在时不会覆盖
docker compose up -d --build                            # 仅 CPU 也能启动，语义检索自动降级

# 机器有 NVIDIA GPU 时，额外启动 compose 内的 bge-m3 向量服务
docker compose --profile gpu up -d --build

docker compose ps
```

默认只绑定本机回环地址：

- 控制台：<http://localhost:3000>（`/docs` 也由控制台同源代理到 API 文档）
- API：<http://localhost:8001/health>、<http://localhost:8001/ready>

首次使用：打开控制台 →「没有账号？创建人类主体」→ 填显示名、口令，以及 `deploy/dsh/.env` 里的 `DSH_BOOTSTRAP_SECRET`。这是人类账号的引导口令，请像密码一样保管；不准备再注册新人类账号时可把它换成新的随机值，再执行 `docker compose up -d --force-recreate api`（已有账号不受影响，新值需重启后生效）。

说明：

- 端口想改就改 `deploy/dsh/.env` 里的 `DSH_API_PORT` / `DSH_WEB_PORT`；不要随意改成 `0.0.0.0` 暴露到不可信网络，公网入口/HTTPS 反向代理不在本 Compose 范围内。
- 如果本机之前用开发脚本启动过 DSH-API（默认占用 `127.0.0.1:8001`），先停掉那个进程或改用其他 `DSH_API_PORT`，否则启动 Compose 会端口冲突；下面的 Windows 自启动脚本使用的就是本节的完整 Compose 栈。
- 原开发环境的 Postgres 卷不会被复用，账号、空间、记忆不会自动迁移过来。需要备份/迁移时请用 `pg_dump`；`docker compose down` 保留数据卷，`docker compose down -v` 会永久删除它们。
- Linux/macOS 没有 PowerShell 时，手动复制 `.env.example` 为 `.env`，至少替换 `DSH_DB_PASSWORD`、`DSH_APP_DB_PASSWORD`、`DSH_JWT_SECRET`、`DSH_BOOTSTRAP_SECRET`（数据库密码需 URL 安全字符），再执行同样的 `docker compose` 命令。
- 默认未启动 vLLM 时，记忆写入仍成功并生成关键词投影，检索降级为关键词；等待向量请求失败通常会让写入/混合检索多等几秒（实测约 4 秒），纯 `KEYWORD` 检索不受影响。显式向量投影/重建会返回 `SERVICE_UNAVAILABLE / EMBEDDING-UPSTREAM`。使用外部嵌入服务时改 `.env` 的 `DSH_EMBEDDING_BASE_URL`，并保证 `api` 容器可访问。

## 本机开发启动

前置：Docker Desktop、Python 3.11+、Node 20+、pnpm 9+。

```powershell
# 1) 基础设施 + 迁移 + 两个后端 + 两个前端
powershell -ExecutionPolicy Bypass -File scripts\dev.ps1
#    需要本地向量检索（vLLM + BAAI/bge-m3，NVIDIA GPU）时：
powershell -ExecutionPolicy Bypass -File scripts\dev.ps1 -WithVllm

# 2) 演示数据（可重复执行，自动复用已存在的主体/空间/项目/工具）
apps\dsh-api\.venv\Scripts\python.exe scripts\seed_demo.py
```

### 本机可选：Windows 登录后自动运行完整 Compose 栈

这是 Windows 开发机的便利脚本，不属于新的部署方案，也不影响 Linux/macOS 直接使用上面的 Docker Compose。先按上一节生成 `deploy/dsh/.env`；下面命令会注册一个**当前用户的 Windows 登录计划任务**，登录后隐藏执行幂等的 `docker compose --profile gpu up -d`（使用 `deploy/dsh` 的 `.env`），保持 Postgres、DSH-API、DSH-Web 与 vLLM 运行，并立即执行一次：

```powershell
powershell -ExecutionPolicy Bypass -File scripts\install-autostart.ps1 -WithVllm

# 没有 NVIDIA GPU 的机器省略 -WithVllm，只保持 Postgres、API、Web 运行：
powershell -ExecutionPolicy Bypass -File scripts\install-autostart.ps1

# 取消登录自启动（运行中的容器不会被停掉）
powershell -ExecutionPolicy Bypass -File scripts\install-autostart.ps1 -Uninstall
```

- 停止已运行的完整栈：`cd deploy\dsh` 后执行 `docker compose --profile gpu down`（加 `-v` 会永久删除数据卷，谨慎）。
- 任务名为 `DSH-RH-API`，可在「任务计划程序」中查看或删除。除登录触发外，它每分钟自检一次并确保 Compose 栈启动；单次运行若发现容器已齐全则很快退出，重叠运行会被跳过。计划任务通过 `wscript.exe` 运行 `run-dsh-compose-hidden.vbs`，再由它隐藏启动 `run-dsh-compose.ps1`，避免 PowerShell 作为控制台程序每分钟闪现一个黑框。
- 若登录时 Docker 引擎尚未就绪，`run-dsh-compose.ps1` 会尝试自动启动 Docker Desktop（常见安装位置：`%LOCALAPPDATA%\Programs\DockerDesktop\Docker Desktop.exe`），再等待最多 6 分钟；Compose 内各服务配置了 `restart: unless-stopped`，容器退出后由 Docker 自动恢复。
- 日志：`deploy\dsh\logs\`（`compose-launcher.log` 是自启动检查日志，`compose-up.out.log` / `compose-up.err.log` 是 Compose 输出）。
- 只让本机访问：默认由 `.env` 的 `DSH_API_BIND_IP` / `DSH_WEB_BIND_IP` 控制为 `127.0.0.1`；脚本会按 `DSH_API_PORT` 检查 API 健康。若要共享或暴露到局域网，请自行修改绑定并配置 HTTPS 反向代理，本 Compose 不提供公网加固。

访问：

- DSH 控制台 <http://localhost:3000>，API 文档 <http://localhost:8001/docs>
- Picko 控制台 <http://localhost:3001>，API 文档 <http://localhost:8002/docs>
- Temporal UI <http://localhost:8080>，MinIO <http://localhost:9001>

演示账号：DSH `rico` / `Passw0rd!123`；Picko `rico@example.com` / `Passw0rd!123`。

## 质量门禁

```powershell
# DSH
cd apps\dsh-api
.\.venv\Scripts\python.exe -m pytest -q          # 63 passed（含多客户端接入、多账号隔离与记忆完整性用例）
.\.venv\Scripts\python.exe -m ruff check src tests migrations

# Picko
cd ..\picko-api
.\.venv\Scripts\python.exe -m pytest -q          # 18 passed
.\.venv\Scripts\python.exe -m ruff check src tests migrations

# 前端
cd ..\..
pnpm --filter @dsh-rh/dsh-web build
pnpm --filter @dsh-rh/picko-web build

# 接口合同
powershell -ExecutionPolicy Bypass -File scripts\export_openapi.ps1
```

## 功能覆盖

逐条覆盖审核（636 条，已实现 376 / 部分 187 / 未实现 73）见 [`docs/功能覆盖审核.md`](docs/功能覆盖审核.md)。

### 多客户端接入（DSH / Trae / Claude Desktop / Cursor / Gemini CLI）

- MCP 端点：`POST http://127.0.0.1:8001/mcp`（Streamable HTTP，Bearer Token；工具按 scope 过滤）。
- 客户端令牌：`POST /v1/tokens` 签发 `dsh_pat_...`，可按客户端独立签发、限制 scope、过期与撤销；
  主体的 scope 也存为数据（`principals.scopes`），登录按数据下发。
- 接入文档：[`docs/客户端接入.md`](docs/客户端接入.md)；DSH 配置型 bundle：`integrations/dsh-mcp-bundle/`；
  stdio 桥接包：`packages/dsh-rh-mcp-bridge/`（Trae / Cursor / Claude Desktop / Gemini CLI 等）。
- 路由级 scope 声明见 `apps/dsh-api/src/dsh_api/authz.py`，未登记的业务路由默认拒绝。

### DSH（D1–D16）

| 组 | 能力 | 关键落地 |
| --- | --- | --- |
| D1 | 身份与主体 | 注册/登录/刷新轮换、HUMAN/AGENT/PERSONA/SERVICE、whoami |
| D2 | 记忆空间 | 私有/项目/共享/组织空间、成员与角色、归档、整体迁移（`/spaces/{id}/migrate` + 控制台入口）、有守卫删除（`DELETE /spaces/{id}` + 控制台入口）、层级树（`GET /v1/spaces/tree` + `/spaces` 层级视图与上级空间选择） |
| D3 | 记忆对象 | 8 类对象、版本化写入、幂等键、标签与标签总览（`/v1/tags`）、发布副本、个人收藏（`/v1/pins`）、主题集合（`/v1/collections`）、每日笔记与时间流（`/v1/timeline`、`/v1/daily-notes/{day}`、`/daily` 月历）、记忆画布（`/v1/canvas/*`、`/canvas` 拖拽布局） |
| D4 | 记忆操作 | 创建/更新/归档/恢复、内容规范化、幂等重放、变更提议与批准（`/objects/{id}/proposals`）、导入导出（`/import`、`/export`） |
| D5 | 权限 | `can_read/can_write/can_admin`、显式授权、决策与出域投递 |
| D6 | 检索 | 写入自动投影（文本分段与向量解耦，旧版本投影自动替换）、1024 维向量（vLLM + bge-m3，按模型过滤）、向量服务探活（`/v1/retrieval/embedding?probe=true`）、向量+全文混合检索、标签/来源/时间过滤、中文二元组兜底、记忆问答（`/v1/retrieval/ask`，模型不可用自动降级为证据列表）、权限过滤 |
| D7 | 关系 | 8 种关系类型、去重与删除、记忆图谱（`/v1/graph`）、反链（`/objects/{id}/backlinks`） |
| D8 | 溯源 | 来源记录、置信度、血缘查询 |
| D9 | 版本演化 | 版本列表/单版本、diff、回滚、快照与快照恢复 |
| D10 | 生命周期 | 到期字段、到期归档、后台定时巡检（`DSH_LIFECYCLE_INTERVAL_SECONDS`）、7 天到期统计、恢复 |
| D11 | 删除/审计/转移/恢复 | 四阶段删除与验证（覆盖版本、检索索引、附件文件/行、提议、溯源摘录、幂等响应、关系/收藏/集合/快照）、哈希链审计、所有权转移、完整性校验 |
| D12 | 转换处理 | 规范化/标签/摘要/重复检测（`enrich`、`duplicates`） |
| D13 | 多模态 | Base64 上传下载、内联预览（图片缩略图 / 文本片段）、预签名登记、按魔数探测元数据（图片尺寸/音频采样率与时长/视频时长/PDF 页数/文本行数） |
| D14 | Agent 记忆能力 | Agent 主体、首次接入授权（`agent_owners`）、自主建空间与整理（`POST /v1/agents/me/organize`）、能力绑定（`agent_bindings`）、AI 记忆观察室（元数据只读 + Persona 授权门禁） |
| D15 | 异构接入 | MCP Streamable HTTP（通知/会话/批量/SSE、工具标注与 scope 过滤）、stdio 桥接、Python SDK、REST |
| D16 | 评估与维护 | 维护报告、审计完整性、检索质量与覆盖度指标、综合健康分（`/v1/maintenance/metrics`） |

### Picko（P1–P18）

| 组 | 能力 | 关键落地 |
| --- | --- | --- |
| P1 | 用户与账户 | 注册/登录/刷新轮换、JWT |
| P2 | Provider | 注册/配置、凭证加密、凭证验证、在线探活与可用性记录、能力注册、月度 token 配额与单价配置（`PATCH /providers/{id}`）、调用计量与成本统计（`/providers/{id}/usage`）、多 Provider 路由与故障转移（`POST /v1/inference/chat`） |
| P3 | AI 接入层 | OpenAI 兼容统一调用（`POST /providers/{id}/invoke`，vLLM / OpenAI / DeepSeek）、端点登记、模型名与能力标签；非兼容适配器显式拒绝 |
| P4 | Agent 身份 | 注册、Persona、状态、成功/失败计数 |
| P5 | Agent 能力 | 能力表、能力标签 |
| P6 | 项目管理 | 项目 CRUD、状态机、成员 |
| P7 | 团队与负责人 | LEADER/REVIEWER/VERIFIER/MEMBER、负责人 Agent |
| P8 | 任务管理 | 任务 CRUD、依赖阻塞、状态流转校验 |
| P9 | 编排调度 | 计划/派发/多轮闭环（`orchestration/run`）、Temporal worker |
| P10 | Agent 协作 | 协作事件、任务委派与集成交付 |
| P11 | 工具运行时 | 工具注册/发现/分类/版本、授权/撤销、LOCAL/HTTP/MCP 真实执行、安全检查、执行日志与结果 |
| P12 | Workspace | 工作区、文件登记与版本 |
| P13 | 成果管理 | 成果登记、SHA256、审核结论 |
| P14 | 决策治理 | 决策、风险分级、审批请求与解决 |
| P15 | 审核验证 | 成果审核（ACCEPT/REJECT/REQUEST_CHANGES）、验证记录 |
| P16 | 项目权限 | 项目成员鉴权、跨用户隔离 |
| P17 | 执行监控 | 项目 monitor 指标、执行事件、决策/审批/成果统计、模型调用日志与成本/成功率、控制台 Provider「用量」面板（调用数/成功率/tokens/成本/失败原因） |
| P18 | DSH 记忆集成 | Agent 与 DSH 主体绑定、项目记忆回写、DSH 不可达时降级 |

### 共同能力（C1–C4）

- C1 统一身份关联：Picko Agent ↔ DSH principal 绑定（`/v1/agents/{id}/dsh-link`）。
- C2 统一授权与安全：DSH 数据库层 FORCE RLS + 应用层判定；Picko 成员角色；Provider 凭证 Fernet 加密。
- C3 通信与数据交换：Outbox 事件与状态机、Webhook 订阅/派发/投递记录（HMAC-SHA256）、Temporal 工作流、DSH 回写、OpenAPI 合同快照、Python SDK。
- C4 系统管理：`/health`、`/ready`、审计查询、维护报告与指标、生命周期任务。

## 关键实现说明

- **数据库即边界**：DSH 应用连接使用 `dsh_app` 角色并强制 RLS；每次会话 `set_config('app.principal_id', …, true)`，越权读写由策略拒绝；迁移与管理操作走 `admin` 引擎。
- **审计链**：`audit_events` 追加写并以 `prev_hash → entry_hash` 串成 SHA256 链，`/v1/audit/integrity` 可验证断裂。
- **四阶段删除**：`DeletionRequest → Plan → Execute → Verify`，任一阶段未完成都不会宣称擦除；删除范围包括附件（含本地文件/S3 对象）、提议正文、溯源摘录、幂等响应、关系/收藏/集合/快照，验证统计逐项归零。
- **检索**：向量统一由 vLLM 提供（OpenAI 兼容 `/v1/embeddings`，默认模型 `BAAI/bge-m3`、1024 维），切片一次性批量向量化；pgvector HNSW + `tsvector` 混合打分（向量 0.7 / 全文 0.3）。写入时自动建立文本投影并尽力补向量（`DSH_AUTO_PROJECT_ON_WRITE`、`DSH_EMBEDDING_AUTO_TIMEOUT_SECONDS`），vLLM 不可用不影响记忆保存与关键词检索；向量检索只使用当前 embedding 模型；重建项目时旧版本投影会被替换。配置项：`DSH_EMBEDDING_BASE_URL`（默认 `http://localhost:8000/v1`）、`DSH_EMBEDDING_MODEL`、`DSH_EMBEDDING_API_KEY`、`DSH_EMBEDDING_DIM`、`DSH_EMBEDDING_TIMEOUT_SECONDS`。
- **工具运行时安全**：只允许 `http/https`，超时上限 10s，响应体截断 64KB，LOCAL 仅执行内置白名单处理器，所有失败归一为可审计的调用记录。
- **测试隔离**：pytest 使用 `dsh_test` / `picko_test` 独立库并自动迁移，不触碰演示数据。

## AI 记忆观察室（Agent 归属与隔离）

- **首次接入授权**：人类创建 AGENT/PERSONA 时自动写入 `dsh.agent_owners`；已自助注册的 Agent 可由人类 `POST /v1/agents/{id}/claim` 认领。归属只建立一次，之后 Agent 自主管理记忆。
- **Agent 自主**：Agent 用自己的令牌 `POST /v1/spaces` 建私有空间、写/改/关联记忆、`POST /v1/agents/me/organize` 触发整理（重建检索投影并记录完成时间）；通过 MCP 也可用 `space_list` / `space_create` / `agent_organize` 完成同样的自助操作。
- **隔离**：Agent 之间默认互不可见；人类不能读 Agent 私有空间；Agent 也不能读人类空间；不同 HUMAN 账号之间同样隔离（目录只显示自己与名下 Agent，审计只显示自己与名下 Agent 的动作，令牌只能管理自己与名下 Agent 的）。组织空间不再隐式可读，跨主体访问一律走显式成员或 `share_grants`（`0013_agent_isolation`、`0017_isolation`）。人类只能查看名下 Agent 的元数据与标题，正文仍需 Persona/ShareGrant 授权。
- **审计脱敏**：审计不保存检索词/提问原文，只保存哈希与长度；`/v1/audit/integrity` 返回全局链的聚合摘要（事件数/是否完整/链头），不返回其他账号的 payload。
- **观察室**：`GET /v1/agents/mine`、`GET /v1/agents/{id}/observatory`（记忆数、长期记忆、每日记录、知识关系、空间数、最近更新/整理、授权活动，均不含正文）、`GET /v1/agents/{id}/memory-map`（星图节点/关系，仅标题与结构）。聚合由 `SECURITY DEFINER` 函数完成，并校验调用者是否为该 Agent 的 owner。
- **Persona 门禁**：`GET /v1/agents/{id}/memories/{object_id}` 在无授权时返回 `403 PERSONA-GRANT-REQUIRED`（「此记忆尚未获得 Persona 授权。」）；Agent 通过 `POST /v1/grants` 分享、`/v1/grants/{id}/revoke` 收回。
- **控制台**：`/agents` 列出我的 AI 与元数据，`/agents/[id]` 渲染神经元星图（滚轮缩放、拖拽平移、悬停标题、点击查看/门禁）。

## 已知边界

- 要求 OAuth 2.1 的云连接器（如 ChatGPT 桌面端 / Gemini 桌面端的远程连接器形态）尚未支持：当前本地与自托管客户端使用 API Token；OAuth 与公网 HTTPS 入口留待后续阶段。
- 本地语义检索依赖 vLLM 向量服务（`BAAI/bge-m3`，需 NVIDIA GPU；`scripts\dev.ps1 -WithVllm` 或 `docker compose --profile gpu up -d vllm`）。未启动 vLLM 时：写入仍会成功并生成关键词分段；显式投影/重建返回 `SERVICE_UNAVAILABLE / EMBEDDING-UPSTREAM`；`HYBRID` 检索自动降级为关键词并返回 `degraded: true`，`VECTOR` 模式报错。
- 预设对象存储（MinIO）为可选路径：未启动时仍可用本地附件上传/下载与元数据探测。
- Temporal 工作流在无 Temporal 服务时不会阻塞 HTTP 主链路，编排接口提供同步闭环作为本地可验收路径。

## 许可证

本项目采用 [MIT License](LICENSE) 开源。
