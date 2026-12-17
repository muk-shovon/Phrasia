"""Stripe billing: checkout/portal via the REST API, signed idempotent webhooks.

No Stripe SDK dependency: calls go through httpx with the secret key from
``STRIPE_SECRET_KEY``. When billing is not configured the API says so (503)
instead of pretending. Webhook signatures use Stripe's ``t=...,v1=...``
HMAC scheme with a 300-second tolerance, and every event id is claimed
atomically in ``webhook_events`` before processing, so redeliveries are
safe no-ops.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import time
from typing import Any, Callable

from backend import plans
from backend.config import public_base_url
from backend.db import repository

_API_BASE = "https://api.stripe.com/v1"
_SIGNATURE_TOLERANCE = 300

# price_id (from env-configured mapping) -> plan name, plus metadata fallback.
def price_to_plan(price_id: str) -> str | None:
    for plan in plans.all_plans():
        if plan["stripe_price_id"] and plan["stripe_price_id"] == price_id:
            return plan["name"]
    return None


def configured() -> bool:
    return bool(os.environ.get("STRIPE_SECRET_KEY", "").strip())


def _stripe_request(method: str, path: str, params: dict[str, Any],
                    transport: Any = None) -> dict[str, Any]:
    import httpx

    key = os.environ.get("STRIPE_SECRET_KEY", "").strip()
    if not key:
        raise BillingNotConfigured()
    client_kwargs: dict[str, Any] = {"timeout": 30.0}
    if transport is not None:
        client_kwargs["transport"] = transport
    with httpx.Client(**client_kwargs) as client:
        response = client.request(
            method,
            f"{_API_BASE}{path}",
            data=params,
            headers={"Authorization": f"Bearer {key}"},
        )
    if response.status_code >= 400:
        raise BillingError(f"Stripe request failed ({response.status_code}).")
    data = response.json()
    return data if isinstance(data, dict) else {}


class BillingNotConfigured(Exception):
    """Raised when no Stripe secret key is configured."""


class BillingError(Exception):
    """Raised when Stripe rejects a request."""


class WebhookSignatureError(Exception):
    """Raised when a webhook signature is invalid or stale."""


def verify_webhook_signature(payload: bytes, header: str, secret: str) -> None:
    if not secret:
        raise BillingNotConfigured()
    timestamp = ""
    signatures: list[str] = []
    for part in header.split(","):
        part = part.strip()
        if part.startswith("t="):
            timestamp = part[2:]
        elif part.startswith("v1="):
            signatures.append(part[3:])
    if not timestamp or not signatures:
        raise WebhookSignatureError("Missing webhook signature.")
    try:
        ts = int(timestamp)
    except ValueError as exc:
        raise WebhookSignatureError("Invalid webhook timestamp.") from exc
    if abs(int(time.time()) - ts) > _SIGNATURE_TOLERANCE:
        raise WebhookSignatureError("Webhook timestamp outside tolerance.")
    signed = f"{timestamp}." + payload.decode("utf-8", "replace")
    expected = hmac.new(
        secret.encode(), signed.encode(), hashlib.sha256
    ).hexdigest()
    if not any(hmac.compare_digest(expected, candidate) for candidate in signatures):
        raise WebhookSignatureError("Invalid webhook signature.")


def create_checkout_session(*, user_id: str, email: str | None, plan_name: str,
                            transport: Any = None) -> dict[str, Any]:
    plan = plans.get(plan_name)
    price_id = plan["stripe_price_id"]
    if not price_id:
        raise BillingError(f"No Stripe price is configured for the {plan['label']} plan.")
    base = public_base_url() or "http://127.0.0.1:8000"
    session = _stripe_request(
        "POST",
        "/checkout/sessions",
        {
            "mode": "subscription",
            "line_items[0][price]": price_id,
            "line_items[0][quantity]": 1,
            "success_url": f"{base}/#/settings?billing=success",
            "cancel_url": f"{base}/#/settings?billing=cancelled",
            "client_reference_id": user_id,
            "metadata[user_id]": user_id,
            "metadata[plan]": plan["name"],
            "subscription_data[metadata][user_id]": user_id,
            "subscription_data[metadata][plan]": plan["name"],
            **({"customer_email": email} if email else {}),
        },
        transport=transport,
    )
    return {"id": str(session.get("id") or ""), "url": str(session.get("url") or "")}


def create_portal_session(*, customer_id: str, transport: Any = None) -> dict[str, Any]:
    base = public_base_url() or "http://127.0.0.1:8000"
    session = _stripe_request(
        "POST",
        "/billing_portal/sessions",
        {"customer": customer_id, "return_url": f"{base}/#/settings"},
        transport=transport,
    )
    return {"id": str(session.get("id") or ""), "url": str(session.get("url") or "")}


def _plan_from_object(obj: dict[str, Any]) -> str | None:
    metadata = obj.get("metadata") if isinstance(obj.get("metadata"), dict) else {}
    plan = str(metadata.get("plan") or "").strip().lower()
    if plan and plan in {item["name"] for item in plans.all_plans()}:
        return plan
    items = obj.get("items") if isinstance(obj.get("items"), dict) else {}
    for item in items.get("data") or []:
        price = item.get("price") if isinstance(item, dict) else None
        if isinstance(price, dict):
            found = price_to_plan(str(price.get("id") or ""))
            if found:
                return found
    return None


def _user_id_for(obj: dict[str, Any], customer_id: str) -> str | None:
    metadata = obj.get("metadata") if isinstance(obj.get("metadata"), dict) else {}
    user_id = str(metadata.get("user_id") or obj.get("client_reference_id") or "")
    if user_id and repository.get_user(user_id):
        return user_id
    # Fall back to the subscription/client reference stored on the user row.
    if customer_id:
        with repository._db() as conn:
            row = conn.execute(
                "SELECT user_id FROM subscriptions WHERE customer_id = ?", (customer_id,)
            ).fetchone()
            if row is not None:
                return str(row["user_id"])
    return user_id or None


def apply_webhook_event(event: dict[str, Any]) -> dict[str, Any]:
    """Apply one verified Stripe event. Idempotency is enforced by the caller
    claiming the event id first (see routes_billing)."""
    event_type = str(event.get("type") or "")
    obj = event.get("data", {}).get("object", {}) if isinstance(event.get("data"), dict) else {}
    if not isinstance(obj, dict):
        obj = {}
    customer_id = str(obj.get("customer") or "")
    user_id = _user_id_for(obj, customer_id)
    if event_type == "checkout.session.completed":
        subscription_id = str(obj.get("subscription") or "")
        plan = _plan_from_object(obj) or "pro"
        if user_id:
            repository.upsert_subscription(
                user_id, customer_id=customer_id,
                subscription_id=subscription_id, plan=plan, status="active",
            )
            repository.update_user_plan(user_id, plan)
        return {"user_id": user_id, "plan": plan, "status": "active"}
    if event_type in {"customer.subscription.updated", "customer.subscription.created"}:
        plan = _plan_from_object(obj)
        status = str(obj.get("status") or "")
        mapped = {
            "active": "active", "trialing": "active", "past_due": "past_due",
            "canceled": "canceled", "cancelled": "canceled",
            "unpaid": "past_due", "incomplete_expired": "canceled",
        }.get(status, status or "active")
        period_end = obj.get("current_period_end")
        if user_id:
            existing = repository.get_subscription(user_id) or {}
            repository.upsert_subscription(
                user_id,
                customer_id=customer_id or str(existing.get("customer_id") or ""),
                subscription_id=str(obj.get("id") or existing.get("subscription_id") or ""),
                price_id=str(existing.get("price_id") or ""),
                plan=plan or str(existing.get("plan") or "free"),
                status=mapped,
                current_period_end=float(period_end) if period_end else None,
                dunning_started_at=(
                    float(existing.get("dunning_started_at") or time.time())
                    if mapped == "past_due" else None
                ),
            )
            if plan:
                repository.update_user_plan(user_id, plan)
        return {"user_id": user_id, "plan": plan, "status": mapped}
    if event_type == "customer.subscription.deleted":
        if user_id:
            repository.upsert_subscription(
                user_id, customer_id=customer_id, plan="free", status="canceled",
            )
            repository.update_user_plan(user_id, "free")
        return {"user_id": user_id, "plan": "free", "status": "canceled"}
    if event_type == "invoice.payment_failed":
        if user_id:
            existing = repository.get_subscription(user_id) or {}
            repository.upsert_subscription(
                user_id,
                customer_id=customer_id or str(existing.get("customer_id") or ""),
                subscription_id=str(existing.get("subscription_id") or ""),
                price_id=str(existing.get("price_id") or ""),
                plan=str(existing.get("plan") or "free"),
                status="past_due",
                current_period_end=existing.get("current_period_end"),
                dunning_started_at=float(existing.get("dunning_started_at") or time.time()),
            )
        return {"user_id": user_id, "status": "past_due"}
    if event_type == "invoice.payment_succeeded":
        if user_id:
            existing = repository.get_subscription(user_id) or {}
            if existing:
                repository.upsert_subscription(
                    user_id,
                    customer_id=customer_id or str(existing.get("customer_id") or ""),
                    subscription_id=str(existing.get("subscription_id") or ""),
                    price_id=str(existing.get("price_id") or ""),
                    plan=str(existing.get("plan") or "free"),
                    status="active",
                    current_period_end=existing.get("current_period_end"),
                    dunning_started_at=None,
                )
        return {"user_id": user_id, "status": "active"}
    return {"user_id": user_id, "status": "ignored"}
