"""出站 URL 安全校验：阻止 SSRF 指向本机/内网/元数据地址。"""

from __future__ import annotations

import ipaddress
import socket
from urllib.parse import urlparse


class OutboundUrlError(ValueError):
    """目标地址不安全或不可达（用于业务层转为可审计的失败记录）。"""


def _blocked_ip(raw: str) -> bool:
    try:
        address = ipaddress.ip_address(raw)
    except ValueError:
        return True
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped:
        address = address.ipv4_mapped
    return bool(
        address.is_private
        or address.is_loopback
        or address.is_link_local
        or address.is_multicast
        or address.is_reserved
        or address.is_unspecified
    )


def validate_outbound_url(url: str, allow_private: bool = False) -> str:
    try:
        parsed = urlparse(url)
    except ValueError as exc:  # noqa: PERF203 - 统一转成安全错误
        raise OutboundUrlError("目标 URL 不合法") from exc
    if parsed.scheme not in ("http", "https"):
        raise OutboundUrlError(f"不允许的协议：{parsed.scheme or 'unknown'}")
    host = parsed.hostname
    if not host:
        raise OutboundUrlError("目标 URL 缺少主机名")
    if allow_private:
        return url
    lower = host.rstrip(".").lower()
    if (
        lower in {"localhost", "metadata.google.internal", "metadata"}
        or lower.endswith(".localhost")
        or lower.endswith(".local")
        or lower.endswith(".internal")
    ):
        raise OutboundUrlError("目标地址不允许指向本机或元数据服务")
    try:
        infos = socket.getaddrinfo(
            host,
            parsed.port or (443 if parsed.scheme == "https" else 80),
            proto=socket.IPPROTO_TCP,
        )
    except socket.gaierror as exc:
        raise OutboundUrlError("目标主机无法解析") from exc
    if any(_blocked_ip(info[4][0]) for info in infos):
        raise OutboundUrlError("目标地址位于内网或保留网段，已拒绝")
    return url
