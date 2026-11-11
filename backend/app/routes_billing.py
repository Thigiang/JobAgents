"""My plan: see it, upgrade to Pro (Stripe Checkout), manage or cancel it (Stripe's customer portal), and the
webhook Stripe calls when something changes.

The webhook has no login: Stripe is the caller. It is trusted only if its signature checks out.
"""
import logging

import stripe
from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from . import billing
from .auth import current_user
from .config import get_settings
from .db import get_db
from .models import User
from .schemas import BillingOut, RedirectOut

router = APIRouter(prefix="/api/billing", tags=["my plan"])
log = logging.getLogger("jobagents.billing")


@router.get("", response_model=BillingOut, summary="My plan and AI credit")
def my_plan(user: User = Depends(current_user)):
    s = get_settings()
    return BillingOut(plan=user.plan, status=user.subscription_status, renews_at=user.plan_renews_at,
                      cancel_at_period_end=user.cancel_at_period_end, payments_enabled=billing.enabled(),
                      free_credit_usd=s.monthly_budget_free_usd, pro_credit_usd=s.monthly_budget_paid_usd,
                      pro_price=s.pro_price_label, can_manage=user.stripe_customer_id is not None)


def _stripe_failed(e: Exception):
    log.error("Stripe call failed: %s", e)
    raise HTTPException(status.HTTP_502_BAD_GATEWAY, "The payment service didn't answer. Please try again.") from None


@router.post("/checkout", response_model=RedirectOut, summary="Start upgrading to Pro (returns Stripe's page)")
def checkout(user: User = Depends(current_user)):
    if not billing.enabled():
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Payments aren't set up on this site yet.")
    if user.plan == "paid":
        raise HTTPException(status.HTTP_409_CONFLICT, "You're already on Pro.")
    try:
        return RedirectOut(url=billing.checkout_url(user))
    except stripe.StripeError as e:
        _stripe_failed(e)


@router.post("/portal", response_model=RedirectOut, summary="Manage or cancel my subscription (returns Stripe's page)")
def portal(user: User = Depends(current_user)):
    if not billing.enabled():
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Payments aren't set up on this site yet.")
    if not user.stripe_customer_id:
        raise HTTPException(status.HTTP_409_CONFLICT, "You don't have a subscription to manage.")
    try:
        return RedirectOut(url=billing.portal_url(user))
    except stripe.StripeError as e:
        _stripe_failed(e)


@router.post("/webhook", include_in_schema=False)
async def webhook(request: Request, db: Session = Depends(get_db)):
    if not billing.enabled():
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Payments aren't set up")
    payload = await request.body()   # the exact bytes: the signature covers them
    try:
        event = billing.verify(payload, request.headers.get("stripe-signature"))
    except (stripe.SignatureVerificationError, ValueError):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Invalid signature") from None
    result = billing.handle(db, event)
    log.info("stripe %s %s: %s", event["type"], event["id"], result)
    return {"received": True}
