# DSH-RH Memory MCP

This bundle registers the DSH-RH MCP server so its tools appear as
`mcp__dshrh__<tool>` inside DeepSeek Harness.

## Requirements

- DSH-RH API reachable at `http://127.0.0.1:8001` (or edit `url` in `cordis.patch.yml`).
- An API token created with `POST /v1/tokens`, saved in the DSH credential store as
  `DSHRH_TOKEN` (or write it under `refs:` in `~/.dsh/.credentials.yaml`). The bundle
  resolves it at runtime through `expandTemplates: true` and `${credential:DSHRH_TOKEN}`;
  no DSH process environment variable is required.
- The token scopes determine which tools are listed: `memory:read` exposes read tools,
  `memory:write` additionally exposes `space_create`, `memory_create`, `memory_append`
  and `agent_organize`.

## Tools

`space_list`, `space_create`, `agent_organize`, `memory_search`, `memory_list`,
`memory_get`, `memory_create`, `memory_append`, `memory_relations`, `memory_provenance`.

## Verification

After the bundle loads, call `mcp__dshrh__space_list` or `mcp__dshrh__memory_search`.
An authentication failure appears as a Chinese error in the tool result; re-issue the token
and update the stored `DSHRH_TOKEN`; the MCP client reconnects automatically when the
resolved credential changes.
