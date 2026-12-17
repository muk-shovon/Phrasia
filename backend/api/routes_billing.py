"""Billing endpoints: plans, checkout, portal, and Stripe webhooks.

Non-webhook endpoints require the current user. The webhook endpoint is
unauthenticated by design — Stripe cannot send our app credentials — and is
protected instead by Stripe's HMAC signature plus atomic event-id claim
(idempotent processing). No other router dependency is attached here.
"""
from __future__ import annotations

import hashlib
import json
import os
import time
from typing import Any

from fastapi import APIRouter, Depends, Header, Request

from backend import billing, plans
from backend.api.deps import get_current_user, ip_hash
from backend.api.errors import fail
from backend.api.schemas import CheckoutRequest
from backend.auth import UserContext
from backend.db import repository

router = APIRouter(prefix="/api/billing", tags=["billing"])


@router.get("/plans")
def list_plans(user: UserContext = Depends(get_current_user)) -> dict[str, Any]:
    return {
        "authenticated": True,
        "billing_configured": billing.configured(),
        "plans": [
            {
                "name": plan["name"],
                "label": plan["label"],
                "daily_words": plan["daily_words"],
                "monthly_words": plan["monthly_words"],
                "max_words_per_request": plan["max_words_per_request"],
                "purchasable": bool(plan["stripe_price_id"] and billing.configured()),
            }
            for plan in plans.all_plans()
        ],
    }


@router.get("/subscription")
def current_subscription(user: UserContext = Depends(get_current_user)) -> dict[str, Any]:
    subscription = repository.get_subscription(user.id) or {}
    usage = repository.get_usage(user.id)
    plan = plans.get(user.plan)
    return {
        "plan": plan,
        "status": subscription.get("status") or "free",
        "customer_id": subscription.get("customer_id") or "",
        "subscription_id": subscription.get("subscription_id") or "",
        "current_period_end": subscription.get("current_period_end"),
        "usage": usage,
    }


@router.post("/checkout")
def checkout(payload: CheckoutRequest, request: Request,
             user: UserContext = Depends(get_current_user)) -> dict[str, Any]:
    if not billing.configured():
        raise fail(503, "Billing is not configured on this deployment.", "billing_not_configured")
    plan = plans.get(payload.plan)
    if plan["name"] == "free":
        raise fail(422, "The free plan needs no checkout; downgrade from the billing portal.", "invalid_plan")
    try:
        session = billing.create_checkout_session(
            user_id=user.id, email=user.email, plan_name=plan["name"]
        )
    except billing.BillingNotConfigured as exc:
        raise fail(503, "Billing is not configured on this deployment.", "billing_not_configured") from exc
    except billing.BillingError as exc:
        raise fail(502, str(exc), "billing_failed") from exc
    repository.record_audit(
        actor_user_id=user.id, ip_hash=ip_hash(request),
        action="billing.checkout_started", target=plan["name"],
    )
    return {"id": session["id"], "url": session["url"], "plan": plan["name"]}


@router.post("/portal")
def portal(request: Request, user: UserContext = Depends(get_current_user)) -> dict[str, Any]:
    if not billing.configured():
        raise fail(503, "Billing is not configured on this deployment.", "billing_not_configured")
    subscription = repository.get_subscription(user.id) or {}
    customer_id = str(subscription.get("customer_id") or "")
    if not customer_id:
        raise fail(409, "No billing customer exists yet. Start a checkout first.", "no_subscription")
    try:
        session = billing.create_portal_session(customer_id=customer_id)
    except billing.BillingError as exc:
        raise fail(502, str(exc), "billing_failed") from exc
    repository.record_audit(
        actor_user_id=user.id, ip_hash=ip_hash(request),
        action="billing.portal_opened", target=customer_id,
    )
    return {"id": session["id"], "url": session["url"]}


@router.post("/webhook/stripe")
async def stripe_webhook(
    request: Request,
    stripe_signature: str = Header(default="", alias="Stripe-Signature"),
) -> dict[str, Any]:
    secret = os.environ.get("STRIPE_WEBHOOK_SECRET", "").strip()
    if not secret:
        raise fail(503, "Webhook handling is not configured on this deployment.", "billing_not_configured")
    payload = await request.body()
    try:
        billing.verify_webhook_signature(payload, stripe_signature, secret)
    except billing.BillingNotConfigured as exc:
        raise fail(503, "Webhook handling is not configured on this deployment.", "billing_not_configured") from exc
    except billing.WebhookSignatureError as exc:
        raise fail(400, "Invalid webhook signature.", "invalid_signature") from exc
    try:
        event = json.loads(payload.decode("utf-8"))
    except (ValueError, UnicodeDecodeError) as exc:
        raise fail(400, "Invalid webhook payload.", "invalid_payload") from exc
    event_id = str(event.get("id") or "")
    event_type = str(event.get("type") or "")
    if not event_id:
        raise fail(400, "Webhook event has no id.", "invalid_payload")
    if not repository.claim_webhook_event(
        "stripe", event_id, event_type, hashlib.sha256(payload).hexdigest()
    ):
        return {"received": True, "duplicate": True, "event_id": event_id}
    try:
        result = billing.apply_webhook_event(event)
    except Exception:
        repository.release_webhook_event("stripe", event_id)
        raise
    repository.record_audit(
        actor_user_id=str(result.get("user_id") or ""), ip_hash="",
        action="billing.webhook", target=event_type,
        metadata={"event_id": event_id, "processed_at": time.time()},
    )
    return {"received": True, "duplicate": False, "event_id": event_id, **result}
