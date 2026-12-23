# dsh-rh-mcp-bridge

把只支持 stdio 的桌面 MCP 客户端（Trae、Cursor、Claude Desktop、DSH 的 stdio 模式等）
转发到 DSH-RH 的 `streamable-http` MCP 端点 `/mcp`。

- 令牌只从环境变量 `DSHRH_TOKEN`（或 `DSHRH_TOKEN_FILE`）读取，不出现在命令行/配置里。
- 只做 JSON-RPC 转发：工具定义、权限、审计全部由 DSH-RH 服务端负责。
- 支持 `Mcp-Session-Id` 与协商后的 `MCP-Protocol-Version` 透传，兼容 SSE 响应。

## 安装与启动

```powershell
# 在仓库根目录
pip install -e packages\dsh-rh-mcp-bridge
# 客户端会以 stdio 方式启动它：
dsh-rh-mcp
```

环境变量：

| 变量 | 默认 | 说明 |
| --- | --- | --- |
| `DSHRH_MCP_URL` | `http://127.0.0.1:8001/mcp` | DSH-RH MCP 端点 |
| `DSHRH_TOKEN` | 必填 | `POST /v1/tokens` 签发的 `dsh_pat_...` 令牌 |
| `DSHRH_TOKEN_FILE` | — | 也可以把令牌放在文件里（`DSHRH_TOKEN` 优先） |
| `DSHRH_TIMEOUT` | `120` | 单次转发的 HTTP 超时（秒） |
| `DSHRH_DEBUG` | — | 设为 `1` 时向 stderr 输出调试日志（不含令牌） |

## 客户端配置示例

```json
{
  "mcpServers": {
    "dsh-rh": {
      "command": "dsh-rh-mcp",
      "args": [],
      "env": {
        "DSHRH_MCP_URL": "http://127.0.0.1:8001/mcp",
        "DSHRH_TOKEN": "dsh_pat_xxx"
      }
    }
  }
}
```

DSH 使用 stdio 时，注意其 stdio 子进程会清除名称含 `TOKEN/SECRET/KEY` 的继承环境变量，
因此要在配置的 `env` 里显式传入令牌（可用 `!!js process.env.DSHRH_TOKEN`）。

## 测试

```powershell
cd packages\dsh-rh-mcp-bridge
python -m pytest -q
```
