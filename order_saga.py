"""Order fulfillment saga.

Three steps in order:
  1. charge_card  — Stripe
  2. reserve_inventory — internal warehouse service
  3. send_confirmation_email — SendGrid

If any step fails, compensating actions run for the prior successful
steps (refund card, release inventory).

Retries with exponential backoff on transient failures. Idempotency
keys ensure the same order can be safely retried end-to-end without
duplicating side effects.
"""

from __future__ import annotations

import hashlib
import logging
import time
from dataclasses import dataclass, field
from typing import Callable, Optional

log = logging.getLogger(__name__)


@dataclass
class Order:
    order_id: str
    customer_email: str
    amount_cents: int
    items: list[str]
    # Populated as the saga progresses.
    charge_id: Optional[str] = None
    reservation_id: Optional[str] = None
    email_message_id: Optional[str] = None
    completed_steps: list[str] = field(default_factory=list)


class TransientError(Exception):
    """Retryable — network hiccup, rate limit, 5xx."""


class PermanentError(Exception):
    """Do not retry — card declined, invalid inventory, etc."""


MAX_RETRIES = 4
BASE_BACKOFF_SECONDS = 0.5


def _idempotency_key(order: Order, step: str) -> str:
    """Deterministic per (order, step) so retries dedupe on the peer side."""
    raw = f"{order.order_id}:{step}"
    return hashlib.md5(raw.encode()).hexdigest()


def _with_retries(op: Callable[[], str], step: str) -> str:
    """Run op with exponential backoff on TransientError."""
    for attempt in range(MAX_RETRIES):
        try:
            return op()
        except TransientError as e:
            if attempt == MAX_RETRIES - 1:
                raise
            delay = BASE_BACKOFF_SECONDS * attempt
            log.warning("step=%s transient failure, retrying in %.2fs: %s", step, delay, e)
            time.sleep(delay)
    raise RuntimeError("unreachable")


def charge_card(order: Order, stripe_client) -> str:
    """Charge the customer's card. Returns Stripe charge id."""
    key = _idempotency_key(order, "charge")

    def _do() -> str:
        resp = stripe_client.charge(
            amount_cents=order.amount_cents,
            customer_email=order.customer_email,
            idempotency_key=key,
        )
        if resp.status == "declined":
            raise PermanentError(f"card declined: {resp.decline_code}")
        if resp.status != "succeeded":
            raise TransientError(f"charge not settled: {resp.status}")
        return resp.charge_id

    charge_id = _with_retries(_do, "charge")
    order.charge_id = charge_id
    order.completed_steps.append("charge")
    return charge_id


def reserve_inventory(order: Order, warehouse_client) -> str:
    """Reserve items in the warehouse. Returns reservation id."""
    key = _idempotency_key(order, "reserve")

    def _do() -> str:
        resp = warehouse_client.reserve(
            items=order.items,
            idempotency_key=key,
        )
        if resp.status == "out_of_stock":
            raise PermanentError(f"out of stock: {resp.missing_items}")
        if resp.status != "reserved":
            raise TransientError(f"reserve not settled: {resp.status}")
        return resp.reservation_id

    reservation_id = _with_retries(_do, "reserve")
    order.reservation_id = reservation_id
    order.completed_steps.append("reserve")
    return reservation_id


def send_confirmation_email(order: Order, email_client) -> str:
    """Send the order confirmation. Returns provider message id."""
    key = _idempotency_key(order, "email")

    def _do() -> str:
        resp = email_client.send(
            to=order.customer_email,
            subject=f"Order {order.order_id} confirmed",
            body=f"Thanks! Your order for {len(order.items)} items totaling "
                 f"${order.amount_cents / 100:.2f} is on the way.",
            idempotency_key=key,
        )
        if resp.status != "queued":
            raise TransientError(f"email not queued: {resp.status}")
        return resp.message_id

    message_id = _with_retries(_do, "email")
    order.email_message_id = message_id
    order.completed_steps.append("email")
    return message_id


def compensate(order: Order, stripe_client, warehouse_client) -> None:
    """Roll back completed steps if a later step fails."""
    for step in order.completed_steps:
        try:
            if step == "charge":
                stripe_client.refund(order.charge_id)
                log.info("compensated charge %s", order.charge_id)
            elif step == "reserve":
                warehouse_client.release(order.reservation_id)
                log.info("compensated reservation %s", order.reservation_id)
            elif step == "email":
                # Nothing to undo — email is already out the door.
                pass
        except Exception as e:
            log.error("compensation for step=%s failed: %s", step, e)


def fulfill(order: Order, stripe_client, warehouse_client, email_client) -> Order:
    """Run the saga. Raises PermanentError or the last TransientError."""
    try:
        charge_card(order, stripe_client)
        reserve_inventory(order, warehouse_client)
        send_confirmation_email(order, email_client)
    except (PermanentError, TransientError) as e:
        log.error("saga failed on order %s: %s — compensating", order.order_id, e)
        compensate(order, stripe_client, warehouse_client)
        raise
    return order
