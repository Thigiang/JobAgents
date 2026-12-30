"""Plans and payments. No test calls Stripe: a stand-in client records what would be sent, and webhooks are
signed here with a test secret and checked by Stripe's own library, exactly like real ones."""
import hashlib
import hmac
import json
import time

import pytest
import stripe
from sqlalchemy import select

from app import billing
from app.models import User
from app.scoring import user_budget

PW = "correct horse battery"
SECRET = "whsec_test_secret"


@pytest.fixture
def pay(settings):
    settings(payments_on=True, stripe_secret_key="sk_test_x", stripe_webhook_secret=SECRET, stripe_price_id="price_pro")


class FakeStripe:
    """Records calls; answers like Stripe's client (client.v1.checkout.sessions.create(params) and so on)."""

    def __init__(self, fail=False):
        self.calls, self.fail = [], fail
        make = lambda name, url: type("R", (), {"create": lambda _, p: self._record(name, p, url),
                                               "cancel": lambda _, i: self._record(name, i, None)})()
        self.v1 = type("V1", (), {})()
        self.v1.checkout = type("C", (), {"sessions": make("checkout", "https://checkout.stripe.com/c/x")})()
        self.v1.billing_portal = type("B", (), {"sessions": make("portal", "https://billing.stripe.com/p/x")})()
        self.v1.subscriptions = make("cancel", None)

    def _record(self, name, params, url):
        if self.fail:
            raise stripe.APIConnectionError("network down")
        self.calls.append((name, params))
        return {"url": url}


@pytest.fixture
def fake_stripe(monkeypatch):
    fake = FakeStripe()
    monkeypatch.setattr(billing, "client", lambda: fake)
    return fake


def member(make_client, email="a@example.com"):
    c = make_client()
    assert c.post("/api/auth/signup", json={"email": email, "password": PW}).status_code == 201
    return c


def send(client, event: dict, secret=SECRET):
    payload = json.dumps(event).encode()
    t = int(time.time())
    sig = hmac.new(secret.encode(), f"{t}.".encode() + payload, hashlib.sha256).hexdigest()
    return client.post("/api/billing/webhook", content=payload,
                       headers={"stripe-signature": f"t={t},v1={sig}", "content-type": "application/json"})


def sub_event(evt_id, user_id, status="active", kind="updated", created=None, sub_id="sub_1", cancel=False):
    return {"id": evt_id, "type": f"customer.subscription.{kind}", "created": created or int(time.time()),
            "data": {"object": {"id": sub_id, "object": "subscription", "customer": "cus_1", "status": status,
                                "cancel_at_period_end": cancel, "metadata": {"user_id": str(user_id)},
                                "items": {"data": [{"current_period_end": 1_800_000_000}]}}}}


def user(db, email="a@example.com") -> User:
    db.expire_all()
    return db.scalar(select(User).where(User.email == email))


# ---------------------------------------------------------------- the plan page

def test_plan_without_payments_set_up(make_client, db):
    c = member(make_client)
    p = c.get("/api/billing").json()
    assert p["plan"] == "free" and not p["payments_enabled"] and p["free_credit_usd"] == 20.0 and p["pro_credit_usd"] == 15.0
    assert c.post("/api/billing/checkout").status_code == 503
    assert make_client().get("/api/billing").status_code == 401


def test_checkout_sends_the_user_to_stripe(make_client, db, pay, fake_stripe):
    c = member(make_client)
    r = c.post("/api/billing/checkout")
    assert r.status_code == 200 and r.json()["url"].startswith("https://checkout.stripe.com/")
    name, params = fake_stripe.calls[0]
    assert params["mode"] == "subscription" and params["line_items"] == [{"price": "price_pro", "quantity": 1}]
    assert params["client_reference_id"] == str(user(db).id)
    assert params["subscription_data"]["metadata"]["user_id"] == str(user(db).id)
    assert "customer" not in params and "a@example.com" not in json.dumps(params)   # Stripe asks for the email itself
    assert c.post("/api/billing/portal").status_code == 409      # nothing to manage yet


def test_stripe_down_is_a_clear_error(make_client, db, pay, monkeypatch):
    monkeypatch.setattr(billing, "client", lambda: FakeStripe(fail=True))
    r = member(make_client).post("/api/billing/checkout")
    assert r.status_code == 502 and "payment service" in r.json()["detail"]


# ---------------------------------------------------------------- webhooks

def test_webhooks_need_a_valid_signature(make_client, db, pay):
    c = member(make_client)
    uid = user(db).id
    assert send(c, sub_event("evt_1", uid), secret="whsec_wrong").status_code == 400
    assert c.post("/api/billing/webhook", json=sub_event("evt_1", uid)).status_code == 400   # unsigned
    assert user(db).plan == "free"


def test_subscribing_and_cancelling(make_client, db, pay, fake_stripe):
    c = member(make_client)
    uid = user(db).id
    now = int(time.time())
    checkout = {"id": "evt_0", "type": "checkout.session.completed", "created": now,
                "data": {"object": {"mode": "subscription", "customer": "cus_1", "client_reference_id": str(uid)}}}
    assert send(c, checkout).status_code == 200
    assert send(c, sub_event("evt_1", uid, "active", "created", now)).status_code == 200
    u = user(db)
    assert u.plan == "paid" and u.stripe_customer_id == "cus_1" and u.plan_renews_at.year == 2027
    assert user_budget(db, u).limit == 15.0
    p = c.get("/api/billing").json()
    assert p["plan"] == "paid" and p["can_manage"] and c.post("/api/billing/checkout").status_code == 409
    assert c.post("/api/billing/portal").json()["url"].startswith("https://billing.stripe.com/")

    send(c, sub_event("evt_2", uid, "active", created=now + 10, cancel=True))       # cancelled: Pro until period end
    assert user(db).plan == "paid" and user(db).cancel_at_period_end
    send(c, sub_event("evt_3", uid, "canceled", "deleted", now + 20))               # the period ended
    assert user(db).plan == "free" and user_budget(db, user(db)).limit == 20.0


def test_events_apply_once_and_in_order(make_client, db, pay):
    c = member(make_client)
    uid = user(db).id
    now = int(time.time())
    send(c, sub_event("evt_1", uid, "active", created=now))
    send(c, sub_event("evt_2", uid, "past_due", created=now + 10))     # card failed: still Pro while Stripe retries
    assert user(db).plan == "paid" and user(db).subscription_status == "past_due"
    send(c, sub_event("evt_old", uid, "incomplete", created=now - 100))   # arrived late: ignored
    assert user(db).subscription_status == "past_due"
    send(c, sub_event("evt_3", uid, "unpaid", created=now + 20))
    assert user(db).plan == "free"
    send(c, sub_event("evt_2", uid, "active", created=now + 30))     # the same event id again: ignored
    assert user(db).plan == "free"


def test_an_old_subscription_ending_doesnt_downgrade_a_new_one(make_client, db, pay):
    c = member(make_client)
    uid = user(db).id
    now = int(time.time())
    send(c, sub_event("evt_1", uid, "active", created=now, sub_id="sub_new"))
    send(c, sub_event("evt_2", uid, "canceled", "deleted", now + 5, sub_id="sub_old"))
    assert user(db).plan == "paid" and user(db).stripe_subscription_id == "sub_new"


# ---------------------------------------------------------------- deleting an account

def test_deleting_a_pro_account_cancels_the_subscription(make_client, db, pay, fake_stripe):
    c = member(make_client)
    send(c, sub_event("evt_1", user(db).id, "active"))
    assert c.request("DELETE", "/api/auth/me", json={"password": PW}).status_code == 204
    assert fake_stripe.calls == [("cancel", "sub_1")] and user(db) is None


def test_account_stays_if_the_subscription_cant_be_cancelled(make_client, db, pay, monkeypatch):
    c = member(make_client)
    send(c, sub_event("evt_1", user(db).id, "active"))
    monkeypatch.setattr(billing, "client", lambda: FakeStripe(fail=True))
    r = c.request("DELETE", "/api/auth/me", json={"password": PW})
    assert r.status_code == 502 and "wasn't deleted" in r.json()["detail"] and user(db) is not None


def test_free_accounts_delete_without_stripe(make_client, db):
    c = member(make_client)
    assert c.request("DELETE", "/api/auth/me", json={"password": PW}).status_code == 204


def test_beta_keeps_payments_off_even_with_keys(make_client, db, settings):
    """The beta switch: with payments_on false, nothing about Stripe is reachable, whatever keys are set."""
    settings(stripe_secret_key="sk_test_x", stripe_webhook_secret=SECRET, stripe_price_id="price_pro")
    c = member(make_client)
    assert c.get("/api/billing").json()["payments_enabled"] is False
    assert c.post("/api/billing/checkout").status_code == 503
    assert send(c, sub_event("evt_1", user(db).id)).status_code == 503 and user(db).plan == "free"
    s = c.get("/api/scoring/status").json()
    assert s["limit_usd"] == 20.0 and s["payments_enabled"] is False
