"""Pro subscriptions with Stripe.

Who does what:
  - Stripe shows the payment page (Checkout), keeps the card, charges it every month, and has a page where the
    user cancels or changes their card (the customer portal). Card numbers never reach this server.
  - This server sends the user to those pages, and learns what happened from Stripe's webhooks: messages
    Stripe sends to /api/billing/webhook, signed with a secret only Stripe and this server know.
  - A user is on the Pro plan while their subscription is active (or past due, while Stripe retries the card).
    The plan decides their monthly AI credit (config: monthly_budget_paid_usd).

Webhooks can arrive twice, late, or out of order. So each event is applied once (stripe_events table), and an
event older than the last one applied to that user is ignored.
"""
import json
import logging
from datetime import datetime, timezone

import stripe
from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .config import get_settings
from .models import StripeEvent, User

log = logging.getLogger("jobagents.billing")
PAID_STATUSES = {"active", "trialing", "past_due"}   # past_due: Stripe is still retrying the card


class BillingOff(Exception):
    """Payments aren't set up on this server (no Stripe keys)."""


def enabled() -> bool:
    s = get_settings()
    return bool(s.payments_on and s.stripe_secret_key and s.stripe_price_id and s.stripe_webhook_secret)


def client() -> stripe.StripeClient:
    if not enabled():
        raise BillingOff()
    return stripe.StripeClient(get_settings().stripe_secret_key)


# ---------------------------------------------------------------- sending the user to Stripe

def checkout_url(user: User) -> str:
    """A Stripe Checkout page where the user subscribes to Pro. Stripe asks for their email and card."""
    s = get_settings()
    params = {
        "mode": "subscription",
        "line_items": [{"price": s.stripe_price_id, "quantity": 1}],
        "success_url": f"{s.public_url}/account?billing=success",
        "cancel_url": f"{s.public_url}/account?billing=cancelled",
        "client_reference_id": str(user.id),
        # Copied onto the subscription, so its webhooks say which user it belongs to.
        "subscription_data": {"metadata": {"user_id": str(user.id)}},
    }
    if user.stripe_customer_id:          # subscribing again: reuse their Stripe customer (and saved card)
        params["customer"] = user.stripe_customer_id
    return client().v1.checkout.sessions.create(params)["url"]


def portal_url(user: User) -> str:
    """Stripe's page where the user cancels, changes their card, or downloads invoices."""
    return client().v1.billing_portal.sessions.create(
        {"customer": user.stripe_customer_id, "return_url": f"{get_settings().public_url}/account"})["url"]


def cancel_now(user: User) -> None:
    """Used when an account is deleted: stop charging at once."""
    if user.stripe_subscription_id and user.subscription_status not in (None, "canceled", "incomplete_expired"):
        client().v1.subscriptions.cancel(user.stripe_subscription_id)


# ---------------------------------------------------------------- webhooks

def verify(payload: bytes, signature: str | None) -> dict:
    """Check Stripe's signature (raises stripe.SignatureVerificationError if it's wrong), then return the
    event as plain data."""
    stripe.Webhook.construct_event(payload, signature, get_settings().stripe_webhook_secret)
    return json.loads(payload)


def _ts(value) -> datetime | None:
    return datetime.fromtimestamp(value, tz=timezone.utc) if value else None


def _period_end(sub: dict) -> datetime | None:
    # Newer Stripe API versions keep the billing period on each subscription item.
    items = (sub.get("items") or {}).get("data") or []
    return _ts(max((i.get("current_period_end") or 0) for i in items) if items else sub.get("current_period_end"))


def _user_for(db: Session, customer: str | None, user_id: str | None) -> User | None:
    conditions = []
    if customer:
        conditions.append(User.stripe_customer_id == customer)
    if user_id and user_id.isdigit():
        conditions.append(User.id == int(user_id))
    return db.scalar(select(User).where(or_(*conditions))) if conditions else None


def handle(db: Session, event: dict) -> str:
    """Apply one verified event. Returns what was done (for the log and the tests)."""
    try:
        db.add(StripeEvent(id=event["id"], type=event["type"]))
        db.flush()
    except IntegrityError:
        db.rollback()
        return "duplicate"
    obj = event["data"]["object"]
    created = _ts(event.get("created"))
    result = "ignored"

    if event["type"] == "checkout.session.completed" and obj.get("mode") == "subscription":
        user = _user_for(db, None, obj.get("client_reference_id"))
        if user is not None:
            user.stripe_customer_id = obj.get("customer") or user.stripe_customer_id
            result = "linked"

    elif event["type"].startswith("customer.subscription."):
        user = _user_for(db, obj.get("customer"), (obj.get("metadata") or {}).get("user_id"))
        if user is None:
            log.warning("subscription event %s for an unknown customer", event["id"])
        elif user.subscription_synced_at and created and created < user.subscription_synced_at:
            result = "stale"
        elif user.stripe_subscription_id and obj["id"] != user.stripe_subscription_id \
                and user.subscription_status in PAID_STATUSES and obj.get("status") not in PAID_STATUSES:
            result = "other subscription"   # an old, ended subscription mustn't downgrade a current one
        else:
            status = "canceled" if event["type"] == "customer.subscription.deleted" else obj.get("status")
            user.stripe_customer_id = obj.get("customer") or user.stripe_customer_id
            user.stripe_subscription_id = obj["id"]
            user.subscription_status = status
            user.cancel_at_period_end = bool(obj.get("cancel_at_period_end") or obj.get("cancel_at"))
            user.plan_renews_at = _period_end(obj)
            user.subscription_synced_at = created
            user.plan = "paid" if status in PAID_STATUSES else "free"
            result = f"plan {user.plan}"
    db.commit()
    return result
