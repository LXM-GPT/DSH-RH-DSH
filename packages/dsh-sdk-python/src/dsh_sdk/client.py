"""DSH 官方 Python SDK（D15.7）：薄封装、零依赖额外包，仅用 httpx。

用法：
    from dsh_sdk import DshClient
    client = DshClient("http://localhost:8001")
    client.login("rico", "Passw0rd!123")
    space = client.create_space("私人记忆", "PRIVATE")
    obj = client.create_object(space["space_id"], "FACT", "标题", {"text": "内容"}, tags=["验收"])
    hits = client.search("验收")
"""

from __future__ import annotations

from typing import Any, Self

import httpx


class DshError(RuntimeError):
    def __init__(self, status_code: int, code: str, message: str) -> None:
        super().__init__(f"[{status_code}] {code}: {message}")
        self.status_code = status_code
        self.code = code
        self.message = message


class DshClient:
    def __init__(self, base_url: str = "http://localhost:8001", timeout: float = 20.0) -> None:
        self.base_url = base_url.rstrip("/")
        self._http = httpx.Client(base_url=self.base_url, timeout=timeout, trust_env=False)
        self.access_token: str | None = None
        self.refresh_token: str | None = None

    # ---------- 基础设施 ----------
    def close(self) -> None:
        self._http.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    @property
    def headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.access_token}"} if self.access_token else {}

    def _call(self, method: str, path: str, **kwargs: Any) -> Any:
        extra_headers = kwargs.pop("headers", None) or {}
        response = self._http.request(
            method, path, headers={**self.headers, **extra_headers}, **kwargs
        )
        if response.status_code >= 400:
            body = response.json() if response.content else {}
            raise DshError(
                response.status_code,
                body.get("error_code", body.get("code", "UNKNOWN")),
                body.get("message", response.text),
            )
        return response.json() if response.content else None

    def use_token(self, token: str) -> Self:
        """直接使用 API Token（PAT），无需登录。"""
        self.access_token = token
        return self

    # ---------- 身份 ----------
    def register(self, display_name: str, password: str, principal_type: str = "HUMAN",
                 bootstrap_secret: str | None = None) -> dict[str, Any]:
        headers = {"X-Bootstrap-Secret": bootstrap_secret} if bootstrap_secret else {}
        data = self._call("POST", "/v1/auth/register",
                          json={"principal_type": principal_type, "display_name": display_name,
                                "password": password}, headers=headers)
        self._absorb_tokens(data.get("tokens"))
        return data

    def login(self, identifier: str, password: str) -> dict[str, Any]:
        data = self._call("POST", "/v1/auth/login", json={"identifier": identifier, "password": password})
        self._absorb_tokens(data)
        return data

    def _absorb_tokens(self, tokens: dict[str, Any] | None) -> None:
        if tokens:
            self.access_token = tokens.get("access_token")
            self.refresh_token = tokens.get("refresh_token")

    def refresh(self) -> dict[str, Any]:
        data = self._call("POST", "/v1/auth/refresh", json={"refresh_token": self.refresh_token})
        self._absorb_tokens(data)
        return data

    def whoami(self) -> dict[str, Any]:
        return self._call("GET", "/v1/auth/whoami")

    def create_token(self, client_label: str, scopes: list[str],
                     ttl_seconds: int | None = None,
                     principal_id: str | None = None) -> dict[str, Any]:
        payload: dict[str, Any] = {"client_label": client_label, "scopes": list(scopes)}
        if ttl_seconds is not None:
            payload["ttl_seconds"] = ttl_seconds
        if principal_id:
            payload["principal_id"] = principal_id
        return self._call("POST", "/v1/tokens", json=payload)

    def list_tokens(self) -> list[dict[str, Any]]:
        return self._call("GET", "/v1/tokens")["items"]

    def revoke_token(self, token_id: str) -> dict[str, Any]:
        return self._call("POST", f"/v1/tokens/{token_id}/revoke")

    # ---------- 空间与记忆 ----------
    def create_space(self, name: str, space_type: str = "PRIVATE", description: str | None = None) -> dict[str, Any]:
        return self._call("POST", "/v1/spaces",
                          json={"space_type": space_type, "name": name, "description": description})

    def list_spaces(self) -> list[dict[str, Any]]:
        return self._call("GET", "/v1/spaces")["items"]

    def create_object(self, space_id: str, object_type: str, title: str, content: Any,
                      tags: list[str] | None = None, change_summary: str | None = None) -> dict[str, Any]:
        return self._call("POST", "/v1/objects", json={
            "space_id": space_id, "object_type": object_type, "title": title,
            "content": content, "tags": tags or [], "change_summary": change_summary,
        })

    def update_object(self, object_id: str, content: Any, change_summary: str | None = None,
                      tags: list[str] | None = None) -> dict[str, Any]:
        return self._call("PATCH", f"/v1/objects/{object_id}",
                          json={"content": content, "change_summary": change_summary, "tags": tags})

    def list_objects(self, space_id: str | None = None, tag: str | None = None,
                     object_type: str | None = None) -> list[dict[str, Any]]:
        params = {k: v for k, v in {"space_id": space_id, "tag": tag, "object_type": object_type}.items() if v}
        return self._call("GET", "/v1/objects", params=params)["items"]

    def get_object(self, object_id: str) -> dict[str, Any]:
        return self._call("GET", f"/v1/objects/{object_id}")

    def diff(self, object_id: str, from_version: int, to_version: int) -> dict[str, Any]:
        return self._call("GET", f"/v1/objects/{object_id}/versions/diff",
                          params={"from_version": from_version, "to_version": to_version})

    def rollback(self, object_id: str, version_no: int) -> dict[str, Any]:
        return self._call("POST", f"/v1/objects/{object_id}/rollback", json={"version_no": version_no})

    def snapshot(self, object_id: str, label: str | None = None) -> dict[str, Any]:
        return self._call("POST", f"/v1/objects/{object_id}/snapshots", json={"label": label})

    def restore_object(self, object_id: str) -> dict[str, Any]:
        return self._call("POST", f"/v1/objects/{object_id}/restore")

    def transfer_object(self, object_id: str, new_owner: str, reason: str | None = None) -> dict[str, Any]:
        return self._call("POST", f"/v1/objects/{object_id}/transfer",
                          json={"new_owner_principal_id": new_owner, "reason": reason})

    def lifecycle_stats(self) -> dict[str, Any]:
        return self._call("GET", "/v1/maintenance/lifecycle")

    def run_lifecycle(self) -> dict[str, Any]:
        return self._call("POST", "/v1/maintenance/lifecycle/run")

    def enrich(self, object_id: str) -> dict[str, Any]:
        return self._call("POST", f"/v1/objects/{object_id}/enrich")

    def duplicates(self, object_id: str) -> dict[str, Any]:
        return self._call("GET", f"/v1/objects/{object_id}/duplicates")

    def upload_asset(self, object_id: str, filename: str, content: bytes,
                     mime_type: str = "application/octet-stream") -> dict[str, Any]:
        import base64

        return self._call("POST", f"/v1/objects/{object_id}/assets/upload", json={
            "filename": filename,
            "mime_type": mime_type,
            "content_base64": base64.b64encode(content).decode(),
        })

    def download_asset(self, asset_id: str) -> bytes:
        response = self._http.get(f"/v1/assets/{asset_id}/download", headers=self.headers)
        if response.status_code >= 400:
            body = response.json() if response.content else {}
            raise DshError(response.status_code, body.get("code", "UNKNOWN"), body.get("message", response.text))
        return response.content

    # ---------- 权限与检索 ----------
    def grant(self, resource_kind: str, resource_id: str, grantee_principal_id: str,
              permissions: list[str]) -> dict[str, Any]:
        return self._call("POST", "/v1/grants", json={
            "resource_kind": resource_kind, "resource_id": resource_id,
            "grantee_principal_id": grantee_principal_id, "permissions": permissions,
        })

    def revoke(self, grant_id: str) -> dict[str, Any]:
        return self._call("POST", f"/v1/grants/{grant_id}/revoke")

    def search(self, query: str, space_id: str | None = None, limit: int = 10) -> dict[str, Any]:
        payload: dict[str, Any] = {"query": query, "limit": limit}
        if space_id:
            payload["space_id"] = space_id
        return self._call("POST", "/v1/retrieval/search", json=payload)

    def index_object(self, object_id: str) -> dict[str, Any]:
        return self._call("POST", "/v1/retrieval/documents", json={"object_id": object_id})

    # ---------- 删除与审计 ----------
    def request_deletion(self, resource_kind: str, resource_id: str, reason: str) -> dict[str, Any]:
        return self._call("POST", "/v1/deletions",
                          json={"target_kind": resource_kind, "target_id": resource_id, "reason": reason})

    def execute_deletion(self, request_id: str) -> dict[str, Any]:
        return self._call("POST", f"/v1/deletion/requests/{request_id}/execute")

    def verify_deletion(self, request_id: str) -> dict[str, Any]:
        return self._call("POST", f"/v1/deletion/requests/{request_id}/verify")

    def audit_events(self, limit: int = 50) -> list[dict[str, Any]]:
        return self._call("GET", "/v1/audit/events", params={"limit": limit})["items"]

    def verify_audit_chain(self) -> dict[str, Any]:
        return self._call("GET", "/v1/audit/integrity")
