# DSH-RH MCP Bundle（DSH 配置包）

把 DSH-RH 的 `/mcp` 接入 DeepSeek Harness 的配置型 bundle。

1. 启动 DSH-RH 后端（默认 `http://127.0.0.1:8001`）。
2. 用控制台账号签发 API Token：

   ```powershell
   $login = Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8001/v1/auth/login `
     -ContentType application/json -Body '{"identifier":"rico","password":"Passw0rd!123"}'
   $token = Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8001/v1/tokens `
     -Headers @{ Authorization = "Bearer $($login.access_token)" } `
     -ContentType application/json `
     -Body (@{ client_label = "dsh-desktop"; scopes = @("memory:read","memory:write") } | ConvertTo-Json)
   $env:DSHRH_TOKEN = $token.token
   ```

3. 把本目录作为 bundle 安装（通过 `plugin_manager` 或 DSH 文档中的 bundle 安装方式），
   然后重启/重载 DSH。
4. 验证工具：`mcp__dshrh__space_list`、`mcp__dshrh__memory_search`。

令牌不要写进 `cordis.patch.yml`；该文件只引用 `process.env.DSHRH_TOKEN`。
