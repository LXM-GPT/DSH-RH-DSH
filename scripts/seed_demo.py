"""生成可验收的演示数据：两个人类主体 + 空间 + 记忆 + 项目 + 任务。

用法：
    .venv/Scripts/python scripts/seed_demo.py
要求：DSH API 在 8001、Picko API 在 8002 运行。
"""

from __future__ import annotations

import sys

import httpx

DSH = "http://localhost:8001"
PICKO = "http://localhost:8002"
DSH_BOOTSTRAP = {"X-Bootstrap-Secret": "dsh_local_bootstrap"}
PICKO_BOOTSTRAP = {"X-Bootstrap-Secret": "picko_local_bootstrap"}
PASSWORD = "Passw0rd!123"


def main() -> int:
    with httpx.Client(timeout=20.0, trust_env=False) as client:
        try:
            client.get(f"{DSH}/health").raise_for_status()
            client.get(f"{PICKO}/health").raise_for_status()
        except Exception as exc:
            print(f"服务未就绪：{exc}")
            return 1

        # ---------- DSH ----------
        me = client.post(
            f"{DSH}/v1/auth/register",
            json={"principal_type": "HUMAN", "display_name": "rico", "password": PASSWORD},
            headers=DSH_BOOTSTRAP,
        )
        if me.status_code == 409:
            login = client.post(f"{DSH}/v1/auth/login", json={"identifier": "rico", "password": PASSWORD})
            tokens = login.json()
        else:
            me.raise_for_status()
            tokens = me.json()["tokens"]
        dsh_headers = {"Authorization": f"Bearer {tokens['access_token']}"}

        spaces = {}
        existing_spaces = client.get(f"{DSH}/v1/spaces", headers=dsh_headers).json()["items"]
        existing_by_name = {item["name"]: item for item in existing_spaces}
        for name, kind in (("私人记忆", "PRIVATE"), ("DSH-RH 项目", "PROJECT"), ("团队共享", "SHARED")):
            if name in existing_by_name:
                spaces[name] = existing_by_name[name]
                continue
            response = client.post(
                f"{DSH}/v1/spaces",
                json={"space_type": kind, "name": name, "description": "演示空间"},
                headers=dsh_headers,
            )
            if response.status_code == 201:
                spaces[name] = response.json()

        memories = [
            ("蓝鲸项目验收标准", "验收标准：检索 p95 小于 100ms，删除验证 PASS，审计链完整。", "FACT"),
            ("记忆删除的四阶段", "DeletionRequest → Plan → Execute → Verify，任何阶段失败都不能宣称已擦除。", "KNOWLEDGE"),
            ("偏好：中文界面", "所有界面文案使用中文，主色 #10b981。", "PREFERENCE"),
            ("Agent 身份原则", "Agent 身份独立于模型，换模型不换身份，记忆归属不变。", "REFLECTION"),
        ]
        private_space = spaces.get("私人记忆")
        project_space = spaces.get("DSH-RH 项目")
        created = []
        existing_titles = {
            item["title"] for item in client.get(f"{DSH}/v1/objects?limit=100", headers=dsh_headers).json()["items"]
        }
        if private_space:
            for title, content, kind in memories:
                if title in existing_titles:
                    continue
                response = client.post(
                    f"{DSH}/v1/objects",
                    json={
                        "space_id": private_space["space_id"],
                        "object_type": kind,
                        "title": title,
                        "content": {"text": content},
                    },
                    headers=dsh_headers,
                )
                if response.status_code == 201:
                    created.append(response.json())

        # 权限：把一条记忆共享给新的 Agent 主体
        agent = client.post(
            f"{DSH}/v1/principals",
            json={"principal_type": "AGENT", "display_name": "dsh-agent", "password": PASSWORD},
            headers=dsh_headers,
        )
        if agent.status_code == 201 and created:
            client.post(
                f"{DSH}/v1/grants",
                json={
                    "resource_kind": "OBJECT",
                    "resource_id": created[0]["object_id"],
                    "grantee_principal_id": agent.json()["principal_id"],
                    "permissions": ["READ"],
                },
                headers=dsh_headers,
            )

        if project_space and created:
            client.post(
                f"{DSH}/v1/objects/{created[0]['object_id']}/publish",
                json={"target_space_id": project_space["space_id"], "title": "蓝鲸项目验收标准（项目版）"},
                headers=dsh_headers,
            )

        for obj in created:
            client.post(f"{DSH}/v1/retrieval/documents", json={"object_id": obj["object_id"]}, headers=dsh_headers)

        # ---------- Agent 自有记忆空间（观察室演示） ----------
        def ensure_agent_login(name: str) -> tuple[str, dict[str, str]] | None:
            """登录已有 Agent；不存在则由 rico 创建（创建即完成首次接入授权）。"""
            response = client.post(
                f"{DSH}/v1/auth/login", json={"identifier": name, "password": PASSWORD}
            )
            if response.status_code != 200:
                created_agent = client.post(
                    f"{DSH}/v1/principals",
                    json={"principal_type": "AGENT", "display_name": name, "password": PASSWORD},
                    headers=dsh_headers,
                )
                if created_agent.status_code not in (201, 409):
                    return None
                response = client.post(
                    f"{DSH}/v1/auth/login", json={"identifier": name, "password": PASSWORD}
                )
            if response.status_code != 200:
                return None
            headers = {"Authorization": f"Bearer {response.json()['access_token']}"}
            who = client.get(f"{DSH}/v1/auth/whoami", headers=headers).json()
            return str(who["principal_id"]), headers

        rico_id = client.get(f"{DSH}/v1/auth/whoami", headers=dsh_headers).json()["principal_id"]
        agent_login = ensure_agent_login("dsh-agent")
        if agent_login:
            agent_id, agent_headers = agent_login
            client.post(f"{DSH}/v1/agents/{agent_id}/claim", headers=dsh_headers)

            agent_spaces = client.get(f"{DSH}/v1/spaces", headers=agent_headers).json()["items"]
            agent_space = next((item for item in agent_spaces if item["name"] == "烬月 · 私人记忆"), None)
            if not agent_space:
                response = client.post(
                    f"{DSH}/v1/spaces",
                    json={
                        "space_type": "PRIVATE",
                        "name": "烬月 · 私人记忆",
                        "description": "Agent 自主创建的私有记忆空间，人类默认不可读",
                    },
                    headers=agent_headers,
                )
                if response.status_code == 201:
                    agent_space = response.json()

            if agent_space:
                agent_titles = {
                    item["title"]
                    for item in client.get(f"{DSH}/v1/objects?limit=200", headers=agent_headers).json()["items"]
                }
                agent_memories = [
                    ("长期记忆：验收偏好", "主人偏好中文界面与可验证的证据链，拒绝口头完成。", "PREFERENCE", ["长期记忆", "偏好"]),
                    ("长期记忆：检索基线", "检索 p95 目标 100ms；向量统一 vLLM + bge-m3。", "FACT", ["长期记忆", "检索"]),
                    ("长期记忆：删除原则", "四阶段删除必须 Verify=PASS 才能宣称擦除。", "FACT", ["长期记忆", "删除"]),
                    ("洞察：协作节奏", "主人更愿意先看可运行的最小闭环，再补细节。", "REFLECTION", ["洞察"]),
                    ("洞察：文档偏好", "结论先行，证据随后，避免长篇铺垫。", "REFLECTION", ["洞察"]),
                    ("经验：Embedding 排障", "vLLM 未启动时向量检索 503，应先探测 /v1/retrieval/embedding。", "EXPERIENCE", ["经验", "排障"]),
                    ("经验：Docker 回收", "Docker Desktop 会被系统回收，需保活并检查 postgres healthy。", "EXPERIENCE", ["经验", "环境"]),
                    ("任务：本周自我整理", "清理重复标签，重建检索投影，汇总长期记忆。", "NOTE", ["任务"]),
                    ("任务：观察室可见性", "只向主人暴露元数据，正文按 Persona 授权逐条放行。", "NOTE", ["任务"]),
                    ("决策：身份独立于模型", "换模型只更新运行时绑定，不改变 Agent 身份与记忆归属。", "KNOWLEDGE", ["决策"]),
                    ("决策：空间私有优先", "默认建 PRIVATE 空间，跨主体共享一律走显式授权。", "KNOWLEDGE", ["决策"]),
                    ("每日记录 2026-12-20", "今天整理了 24 条记忆，重建检索投影，并向主人分享了 3 条。", "NOTE", ["daily", "daily-2026-12-20"]),
                    ("每日记录 2026-12-19", "完成观察室原型：星图布局、缩放、Persona 授权门禁。", "NOTE", ["daily", "daily-2026-12-19"]),
                    ("每日记录 2026-12-18", "梳理多租户隔离边界：同名 Agent 属于不同人类，互不可见。", "NOTE", ["daily", "daily-2026-12-18"]),
                    ("知识：RLS 边界", "数据库角色 dsh_app + FORCE RLS，越权读写由策略拒绝。", "KNOWLEDGE", ["知识", "安全"]),
                    ("知识：审计链", "审计事件用 prev_hash → entry_hash 串成 SHA256 链。", "KNOWLEDGE", ["知识", "审计"]),
                    ("知识：观察室聚合", "SECURITY DEFINER 函数只返回计数，不返回正文。", "KNOWLEDGE", ["知识", "观察室"]),
                    ("反思：分享要有边界", "分享是例外而非常态；授权必须可被 Agent 自主收回。", "REFLECTION", ["反思"]),
                    ("反思：不要替主人决策", "给出选项与证据，最终决定权留给主人。", "REFLECTION", ["反思"]),
                    ("规划：记忆整理节奏", "每日轻整理、每周深整理，整理完成时间写入观察室。", "NOTE", ["规划"]),
                    ("规划：知识关系补全", "把任务、决策与经验连成可追溯的关系网。", "NOTE", ["规划"]),
                    ("素材：星图配色", "按对象类型分色，hub 节点加大并加发光。", "NOTE", ["素材"]),
                    ("素材：授权提示文案", "「此记忆尚未获得 Persona 授权。」", "NOTE", ["素材"]),
                    ("备忘：多租户命名", "user1 与 user2 的 gpt/trae 是不同主体，显示名相同也互不干扰。", "NOTE", ["备忘"]),
                ]
                agent_created = []
                for title, text, kind, tags in agent_memories:
                    if title in agent_titles:
                        continue
                    response = client.post(
                        f"{DSH}/v1/objects",
                        json={
                            "space_id": agent_space["space_id"],
                            "object_type": kind,
                            "title": title,
                            "content": {"text": text},
                            "tags": tags,
                        },
                        headers=agent_headers,
                    )
                    if response.status_code == 201:
                        agent_created.append(response.json())

                agent_objects = client.get(
                    f"{DSH}/v1/objects?limit=200", headers=agent_headers
                ).json()["items"]
                by_title = {item["title"]: item for item in agent_objects}
                relation_pairs = [
                    ("长期记忆：检索基线", "知识：RLS 边界", "SUPPORTS"),
                    ("长期记忆：删除原则", "知识：审计链", "SUPPORTS"),
                    ("洞察：协作节奏", "反思：不要替主人决策", "REFERENCES"),
                    ("经验：Embedding 排障", "长期记忆：检索基线", "DEPENDS_ON"),
                    ("决策：空间私有优先", "知识：观察室聚合", "REFERENCES"),
                    ("任务：观察室可见性", "素材：授权提示文案", "REFERENCES"),
                ]
                for source_title, target_title, relation in relation_pairs:
                    source = by_title.get(source_title)
                    target = by_title.get(target_title)
                    if not source or not target:
                        continue
                    client.post(
                        f"{DSH}/v1/objects/{source['object_id']}/relations",
                        json={"to_object_id": target["object_id"], "relation_type": relation},
                        headers=agent_headers,
                    )

                # 只分享 3 条：其余保持私有，用于演示 Persona 授权门禁
                existing_grants = client.get(f"{DSH}/v1/grants?limit=100", headers=agent_headers).json()["items"]
                granted_ids = {
                    item["resource_id"] for item in existing_grants if item["resource_kind"] == "OBJECT"
                }
                for title in ("长期记忆：验收偏好", "知识：观察室聚合", "每日记录 2026-12-20"):
                    target = by_title.get(title)
                    if target and target["object_id"] not in granted_ids:
                        client.post(
                            f"{DSH}/v1/grants",
                            json={
                                "resource_kind": "OBJECT",
                                "resource_id": target["object_id"],
                                "grantee_principal_id": rico_id,
                                "permissions": ["READ"],
                            },
                            headers=agent_headers,
                        )

                client.post(f"{DSH}/v1/agents/me/organize", headers=agent_headers)

        # ---------- 第二个租户：验证 Agent 之间互不可见 ----------
        mira = client.post(
            f"{DSH}/v1/auth/register",
            json={"principal_type": "HUMAN", "display_name": "mira", "password": PASSWORD},
            headers=DSH_BOOTSTRAP,
        )
        if mira.status_code == 201:
            mira_tokens = mira.json()["tokens"]
        else:
            mira_tokens = client.post(
                f"{DSH}/v1/auth/login", json={"identifier": "mira", "password": PASSWORD}
            ).json()
        mira_headers = {"Authorization": f"Bearer {mira_tokens['access_token']}"}
        luna = client.post(
            f"{DSH}/v1/principals",
            json={"principal_type": "AGENT", "display_name": "luna", "password": PASSWORD},
            headers=mira_headers,
        )
        if luna.status_code in (201, 409):
            luna_login = client.post(
                f"{DSH}/v1/auth/login", json={"identifier": "luna", "password": PASSWORD}
            )
            if luna_login.status_code == 200:
                luna_headers = {"Authorization": f"Bearer {luna_login.json()['access_token']}"}
                luna_spaces = client.get(f"{DSH}/v1/spaces", headers=luna_headers).json()["items"]
                if not luna_spaces:
                    luna_space = client.post(
                        f"{DSH}/v1/spaces",
                        json={"space_type": "PRIVATE", "name": "Luna 的私人记忆"},
                        headers=luna_headers,
                    )
                    if luna_space.status_code == 201:
                        client.post(
                            f"{DSH}/v1/objects",
                            json={
                                "space_id": luna_space.json()["space_id"],
                                "object_type": "NOTE",
                                "title": "Luna 的私有笔记",
                                "content": {"text": "这条记忆对 rico 与 dsh-agent 都不可见。"},
                            },
                            headers=luna_headers,
                        )

        # ---------- Picko ----------
        user = client.post(
            f"{PICKO}/v1/auth/register",
            json={"email": "rico@example.com", "display_name": "rico", "password": PASSWORD},
            headers=PICKO_BOOTSTRAP,
        )
        if user.status_code == 409:
            session = client.post(
                f"{PICKO}/v1/auth/login", json={"identifier": "rico@example.com", "password": PASSWORD}
            ).json()
        else:
            session = {"tokens": user.json()["tokens"]}
        picko_headers = {"Authorization": f"Bearer {session['tokens']['access_token']}"}

        provider = client.post(
            f"{PICKO}/v1/providers",
            json={
                "name": "本地 vLLM（bge-m3）",
                "kind": "MODEL_API",
                "adapter": "vllm",
                "base_url": "http://localhost:8000/v1",
                "capabilities": ["embedding"],
            },
            headers=picko_headers,
        )
        if provider.status_code == 201:
            provider_id = provider.json()["provider_id"]
        else:
            existing = client.get(f"{PICKO}/v1/providers", headers=picko_headers).json()["items"]
            provider_id = next(
                (item["provider_id"] for item in existing if item["name"] == "本地 vLLM（bge-m3）"), None
            )

        def ensure_agent(name: str, persona: str, model: str, tags: list[str]) -> str | None:
            response = client.post(
                f"{PICKO}/v1/agents",
                json={
                    "name": name,
                    "persona": persona,
                    "provider_id": provider_id,
                    "model_name": model,
                    "capability_tags": tags,
                },
                headers=picko_headers,
            )
            if response.status_code == 201:
                return response.json()["agent_id"]
            listed = client.get(f"{PICKO}/v1/agents", headers=picko_headers).json()["items"]
            return next((item["agent_id"] for item in listed if item["name"] == name), None)

        leader_id = ensure_agent("Leader", "负责拆解目标与调度团队", "qwen3-vl:8b", ["planning"])
        worker_id = ensure_agent("Builder", "负责实现与验证", "gemma3:4b", ["coding", "review"])

        existing_tools = client.get(f"{PICKO}/v1/tools", headers=picko_headers).json()["items"]
        tools_by_name = {item["name"]: item for item in existing_tools}
        for name, kind, description, config in (
            ("text-stats", "LOCAL", "统计文本字数与行数", {"handler": "text.stats"}),
            ("picko-health", "HTTP", "调用 picko-api 健康检查", {"url": f"{PICKO}/health", "method": "GET", "timeout": 3}),
        ):
            tool = tools_by_name.get(name)
            if not tool:
                created_tool = client.post(
                    f"{PICKO}/v1/tools",
                    json={
                        "name": name,
                        "kind": kind,
                        "description": description,
                        "input_schema": {},
                        "config": config,
                    },
                    headers=picko_headers,
                )
                tool = created_tool.json() if created_tool.status_code == 201 else None
            if tool and worker_id:
                client.post(
                    f"{PICKO}/v1/tools/{tool['tool_id']}/grants",
                    json={"agent_id": worker_id, "permissions": ["INVOKE"]},
                    headers=picko_headers,
                )

        projects = client.get(f"{PICKO}/v1/projects", headers=picko_headers).json()["items"]
        existing_project = next((item for item in projects if item["name"] == "DSH-RH 工程化"), None)
        if existing_project:
            project_id = existing_project["project_id"]
        else:
            project = client.post(
                f"{PICKO}/v1/projects",
                json={
                    "name": "DSH-RH 工程化",
                    "goal": "按功能清单完成 DSH 与 Picko 的可运行工程",
                    "constraints": "本地优先、不使用付费外部服务",
                    "success_criteria": "两端测试通过、前端可构建",
                    "leader_agent_id": leader_id,
                },
                headers=picko_headers,
            )
            project_id = project.json()["project_id"] if project.status_code == 201 else None
        if project_id and worker_id:
            client.post(
                f"{PICKO}/v1/projects/{project_id}/members",
                json={"member_kind": "AGENT", "member_id": worker_id, "role": "MEMBER"},
                headers=picko_headers,
            )
        tasks = []
        if project_id and not existing_project:
            for title, priority in (("搭建后端骨架", 5), ("实现记忆权限", 4), ("实现检索与删除", 4)):
                response = client.post(
                    f"{PICKO}/v1/projects/{project_id}/tasks",
                    json={"title": title, "priority": priority, "description": "演示任务"},
                    headers=picko_headers,
                )
                if response.status_code == 201:
                    tasks.append(response.json())
            for task in tasks:
                client.patch(
                    f"{PICKO}/v1/tasks/{task['task_id']}", json={"status": "READY"}, headers=picko_headers
                )

        print("演示数据已生成")
        print(f"DSH   账号 rico / {PASSWORD}")
        print(f"Picko 账号 rico@example.com / {PASSWORD}")
        if project_id:
            print(f"项目 ID {project_id}")
        return 0


if __name__ == "__main__":
    sys.exit(main())
