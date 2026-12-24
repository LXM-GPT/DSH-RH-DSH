# DSH-RH MCP Bundle（DSH 配置包）

把 DSH-RH 的 `/mcp` 接入 DeepSeek Harness 的配置型 bundle。

1. 启动 DSH-RH 后端（默认 `http://127.0.0.1:8001`）。
2. 为 DSH 创建一个独立的 `AGENT` 主体，给它签发 `memory:read`、`memory:write` 的 API Token（`POST /v1/tokens`）。接口与 PowerShell 示例见仓库的 [`docs/客户端接入.md`](../../docs/客户端接入.md)。
3. 在 DSH 的凭据设置里保存名为 `DSHRH_TOKEN` 的凭据，值为 `dsh_pat_...`；也可以写入 `<DSH_HOME>/.credentials.yaml` 的 `refs:` 下（默认文件为 `~/.dsh/.credentials.yaml`）。保存后 DSH 会自动重载并重连，无需把令牌放进进程环境变量。
4. 把本目录作为 bundle 安装（通过 `plugin_manager` 或 DSH 的 bundle 安装方式）。bundle 配置里已启用 `expandTemplates`，只引用 `${credential:DSHRH_TOKEN}`；令牌不会写进本仓库或 `cordis.patch.yml`。
5. 验证工具：`mcp__dshrh__space_list`、`mcp__dshrh__memory_search`。初始连接失败会让该插件激活失败，便于尽早发现令牌缺失或后端不可达。

令牌只保存在本机 DSH 凭据库中，请勿提交到 Git；轮换或撤销令牌后更新 `DSHRH_TOKEN` 即可重新连接。
