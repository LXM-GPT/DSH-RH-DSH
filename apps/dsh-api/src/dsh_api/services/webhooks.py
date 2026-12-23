"""C3.5/C3.6 Webhook 订阅与 Outbox 投递。"""

from __future__ import annotations

import hashlib
import hmac
import json
import uuid
from typing import Any

import httpx
from sqlalchemy import text
from sqlalchemy.orm import Session

from ..config import settings
from ..errors import error
from ..url_guard import OutboundUrlError, validate_outbound_url


def _subscription(row: Any) -> dict[str, Any]:
    return {
        "subscription_id": str(row["subscription_id"]),
        "name": row["name"],
        "target_url": row["target_url"],
        "event_types": list(row["event_types"] or []),
        "status": row["status"],
        "has_secret": row["secret"] is not None,
        "last_delivery_at": row["last_delivery_at"].isoformat() if row["last_delivery_at"] else None,
        "last_status": row["last_status"],
        "last_error": row["last_error"],
        "created_at": row["created_at"].isoformat(),
    }


def list_subscriptions(session: Session) -> list[dict[str, Any]]:
    rows = session.execute(
        text(
            """
            SELECT subscription_id, name, target_url, event_types, status, secret,
                   last_delivery_at, last_status, last_error, created_at
            FROM dsh.webhook_subscriptions
            ORDER BY created_at DESC
            """
        )
    ).mappings().all()
    return [_subscription(row) for row in rows]


def create_subscription(session: Session, owner: uuid.UUID, payload: Any) -> dict[str, Any]:
    exists = session.execute(
        text(
            """
            SELECT 1 FROM dsh.webhook_subscriptions
            WHERE owner_principal_id = :o AND lower(name) = lower(:n)
            """
        ),
        {"o": str(owner), "n": payload.name},
    ).first()
    if exists:
        raise error("CONFLICT", "同名 Webhook 订阅已存在", "WEBHOOK-NAME-TAKEN")
    row = session.execute(
        text(
            """
            INSERT INTO dsh.webhook_subscriptions
                (owner_principal_id, name, target_url, secret, event_types)
            VALUES (:o, :n, :u, :s, :types)
            RETURNING subscription_id, name, target_url, event_types, status, secret,
                      last_delivery_at, last_status, last_error, created_at
            """
        ),
        {
            "o": str(owner),
            "n": payload.name,
            "u": payload.target_url,
            "s": payload.secret,
            "types": payload.event_types,
        },
    ).mappings().one()
    return _subscription(row)


def delete_subscription(session: Session, subscription_id: uuid.UUID) -> dict[str, Any]:
    deleted = session.execute(
        text("DELETE FROM dsh.webhook_subscriptions WHERE subscription_id = :s RETURNING subscription_id"),
        {"s": str(subscription_id)},
    ).first()
    if not deleted:
        raise error("NOT_FOUND", "Webhook 订阅不存在", "WEBHOOK-NOT-FOUND")
    return {"subscription_id": str(subscription_id), "deleted": True}


def _sign(secret: str | None, body: bytes) -> str:
    if not secret:
        return ""
    return hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()


def _post(url: str, body: bytes, secret: str | None, event_type: str) -> int:
    validate_outbound_url(url, settings.dsh_webhook_allow_private)
    headers = {"Content-Type": "application/json", "X-DSH-Event": event_type}
    signature = _sign(secret, body)
    if signature:
        headers["X-DSH-Signature"] = f"sha256={signature}"
    with httpx.Client(timeout=10.0, trust_env=False) as client:
        response = client.post(url, content=body, headers=headers)
        return response.status_code


def dispatch(session: Session, limit: int = 20) -> dict[str, Any]:
    """把到期的 outbox 事件投递给当前主体可见的订阅。"""
    events = session.execute(
        text(
            """
            SELECT event_id, event_type, aggregate_kind, aggregate_id, payload, attempts, max_attempts, created_at
            FROM dsh.outbox_events
            WHERE status IN ('PENDING','FAILED') AND next_attempt_at <= now()
            ORDER BY created_at
            LIMIT :n
            """
        ),
        {"n": limit},
    ).mappings().all()
    subscriptions = session.execute(
        text(
            """
            SELECT subscription_id, target_url, secret, event_types
            FROM dsh.webhook_subscriptions
            WHERE status = 'ACTIVE'
            """
        )
    ).mappings().all()

    delivered = failed = skipped = 0
    for event in events:
        matched = [
            item
            for item in subscriptions
            if not item["event_types"] or event["event_type"] in item["event_types"]
        ]
        if not matched:
            skipped += 1
            session.execute(
                text(
                    """
                    UPDATE dsh.outbox_events
                    SET next_attempt_at = now() + interval '5 minutes'
                    WHERE event_id = :e
                    """
                ),
                {"e": str(event["event_id"])},
            )
            continue

        body = json.dumps(
            {
                "event_id": str(event["event_id"]),
                "event_type": event["event_type"],
                "aggregate_kind": event["aggregate_kind"],
                "aggregate_id": str(event["aggregate_id"]),
                "payload": event["payload"],
                "occurred_at": event["created_at"].isoformat(),
            },
            ensure_ascii=False,
        ).encode("utf-8")

        event_failed = False
        for subscription in matched:
            try:
                status_code = _post(
                    subscription["target_url"], body, subscription["secret"], event["event_type"]
                )
            except httpx.HTTPError as exc:
                status_code = None
                message = str(exc)
            except OutboundUrlError as exc:
                status_code = None
                message = str(exc)
            else:
                message = None if 200 <= status_code < 300 else f"HTTP {status_code}"
            ok = status_code is not None and 200 <= status_code < 300
            session.execute(
                text(
                    """
                    INSERT INTO dsh.webhook_deliveries
                        (subscription_id, event_id, event_type, status, response_status, error)
                    VALUES (:s, :e, :t, :st, :code, :err)
                    """
                ),
                {
                    "s": str(subscription["subscription_id"]),
                    "e": str(event["event_id"]),
                    "t": event["event_type"],
                    "st": "DELIVERED" if ok else "FAILED",
                    "code": status_code,
                    "err": message,
                },
            )
            session.execute(
                text(
                    """
                    UPDATE dsh.webhook_subscriptions
                    SET last_delivery_at = now(), last_status = :code, last_error = :err
                    WHERE subscription_id = :s
                    """
                ),
                {"code": status_code, "err": message, "s": str(subscription["subscription_id"])},
            )
            if ok:
                delivered += 1
            else:
                failed += 1
                event_failed = True

        attempts = int(event["attempts"]) + 1
        if event_failed:
            exhausted = attempts >= int(event["max_attempts"])
            session.execute(
                text(
                    """
                    UPDATE dsh.outbox_events
                    SET status = :status, attempts = :attempts,
                        next_attempt_at = now() + make_interval(mins => :delay),
                        last_error = :err
                    WHERE event_id = :e
                    """
                ),
                {
                    "status": "FAILED" if exhausted else "PENDING",
                    "attempts": attempts,
                    "delay": min(2 ** attempts, 60),
                    "err": "至少一个订阅投递失败",
                    "e": str(event["event_id"]),
                },
            )
        else:
            session.execute(
                text(
                    """
                    UPDATE dsh.outbox_events
                    SET status = 'PUBLISHED', attempts = :attempts, published_at = now(), last_error = NULL
                    WHERE event_id = :e
                    """
                ),
                {"attempts": attempts, "e": str(event["event_id"])},
            )

    return {
        "candidates": len(events),
        "delivered": delivered,
        "failed": failed,
        "skipped": skipped,
    }


def list_events(session: Session, status: str | None, limit: int = 50) -> list[dict[str, Any]]:
    rows = session.execute(
        text(
            """
            SELECT event_id, event_type, aggregate_kind, aggregate_id, status, attempts,
                   next_attempt_at, published_at, last_error, created_at
            FROM dsh.outbox_events
            WHERE (CAST(:status AS text) IS NULL OR status = CAST(:status AS text))
            ORDER BY created_at DESC
            LIMIT :n
            """
        ),
        {"status": status, "n": limit},
    ).mappings().all()
    return [
        {
            "event_id": str(row["event_id"]),
            "event_type": row["event_type"],
            "aggregate_kind": row["aggregate_kind"],
            "aggregate_id": str(row["aggregate_id"]),
            "status": row["status"],
            "attempts": row["attempts"],
            "next_attempt_at": row["next_attempt_at"].isoformat(),
            "published_at": row["published_at"].isoformat() if row["published_at"] else None,
            "last_error": row["last_error"],
            "created_at": row["created_at"].isoformat(),
        }
        for row in rows
    ]


def list_deliveries(session: Session, limit: int = 50) -> list[dict[str, Any]]:
    rows = session.execute(
        text(
            """
            SELECT delivery_id, subscription_id, event_id, event_type, status,
                   response_status, attempts, error, created_at
            FROM dsh.webhook_deliveries
            ORDER BY created_at DESC
            LIMIT :n
            """
        ),
        {"n": limit},
    ).mappings().all()
    return [
        {
            "delivery_id": str(row["delivery_id"]),
            "subscription_id": str(row["subscription_id"]),
            "event_id": str(row["event_id"]),
            "event_type": row["event_type"],
            "status": row["status"],
            "response_status": row["response_status"],
            "attempts": row["attempts"],
            "error": row["error"],
            "created_at": row["created_at"].isoformat(),
        }
        for row in rows
    ]
