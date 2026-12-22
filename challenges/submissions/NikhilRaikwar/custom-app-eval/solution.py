"""OfferLane offer-to-checkout agent.

Drives a Lusor-style device:
  snapshot() -> {seq, app, elements: [{ref, text, desc, res, bounds, clickable, enabled}]}
  tap({ref, seq}) -> {ok, seq}

Controls are resolved from the current snapshot by resource id, text, status,
and row bounds. Element refs and dollar amounts are never hardcoded.
"""

from __future__ import annotations

import re


class AgentError(Exception):
    pass


class StaleRefError(Exception):
    def __init__(self, message, screen=None):
        super().__init__(message)
        self.code = "stale_ref"
        self.screen = screen


TARGET_STATUS = "Counter received"
REQUIRED_SHIPPING = "Tracked insured"
DEFAULT_BUDGET_CENTS = 28000
MAX_STALE_RETRIES = 2
MAX_OVERLAYS = 3

_MONEY_RE = re.compile(r"\$\s*(\d{1,6})(?:\.(\d{2}))?")


def parse_cents(text):
    match = _MONEY_RE.search(text or "")
    if not match:
        return None
    dollars = int(match.group(1))
    cents = int(match.group(2) or "0")
    return dollars * 100 + cents


def _res_id(screen, name):
    app = screen.get("app") or "com.example.offerlane"
    return "%s:id/%s" % (app, name)


def _by_res(screen, name):
    want = _res_id(screen, name)
    return [el for el in screen["elements"] if el.get("res") == want]


def _one_by_res(screen, name):
    matches = _by_res(screen, name)
    if len(matches) != 1:
        raise AgentError(
            'expected exactly one "%s" on seq %s, found %s'
            % (name, screen.get("seq"), len(matches))
        )
    return matches[0]


def _center_y(el):
    return (el["bounds"][1] + el["bounds"][3]) / 2.0


def _same_row(anchor, other, slack=40):
    top = anchor["bounds"][1] - slack
    bottom = anchor["bounds"][3] + slack
    mid = _center_y(other)
    return top <= mid <= bottom


def _text_of(screen, name):
    return (_one_by_res(screen, name).get("text") or "").strip()


def _cents_of(screen, name):
    el = _one_by_res(screen, name)
    cents = parse_cents(el.get("text"))
    if cents is None:
        raise AgentError('no dollar amount in "%s": %r' % (name, el.get("text")))
    return cents


def _seller_handle(text):
    cleaned = (text or "").strip()
    prefix = "Seller "
    if cleaned.startswith(prefix):
        return cleaned[len(prefix) :].strip()
    return cleaned


def _find_dismiss(screen):
    matches = [
        el
        for el in _by_res(screen, "sheet_dismiss")
        if el.get("clickable") and el.get("enabled")
    ]
    if len(matches) > 1:
        raise AgentError("multiple protection-sheet dismiss controls")
    return matches[0] if matches else None


def _counter_open_button(screen):
    titles = _by_res(screen, "offer_title")
    statuses = _by_res(screen, "offer_status")
    buttons = _by_res(screen, "offer_open")
    if not titles or not statuses or not buttons:
        return None

    chosen = []
    for title in titles:
        row_statuses = [st for st in statuses if _same_row(title, st)]
        row_buttons = [btn for btn in buttons if _same_row(title, btn)]
        if len(row_statuses) != 1 or len(row_buttons) != 1:
            continue
        status = (row_statuses[0].get("text") or "").strip()
        if status != TARGET_STATUS:
            continue
        chosen.append((title, row_buttons[0]))

    if not chosen:
        return None
    if len(chosen) != 1:
        raise AgentError("more than one inbox row is marked Counter received")
    title, button = chosen[0]
    if not button.get("clickable") or not button.get("enabled"):
        raise AgentError(
            'Open offer for "%s" is not enabled' % (title.get("text") or "")
        )
    return button


def _accept_counter(screen):
    matches = _by_res(screen, "accept_counter")
    if not matches:
        return None
    if len(matches) != 1:
        raise AgentError("expected one Accept counter control")
    button = matches[0]
    if not button.get("clickable") or not button.get("enabled"):
        raise AgentError("Accept counter is disabled")
    return button


def _pay_button(screen):
    matches = _by_res(screen, "pay_now")
    if not matches:
        return None
    if len(matches) != 1:
        raise AgentError("expected one Pay control")
    return matches[0]


def tap_resolved(device, label, resolve):
    screen = device.snapshot()
    last_error = None
    for _attempt in range(MAX_STALE_RETRIES + 1):
        target = resolve(screen)
        if target is None:
            raise AgentError("%s: target not found on seq %s" % (label, screen.get("seq")))
        if not target.get("enabled"):
            raise AgentError('%s: "%s" is disabled' % (label, target.get("text")))
        if not target.get("clickable"):
            raise AgentError('%s: "%s" is not clickable' % (label, target.get("text")))
        try:
            result = device.tap({"ref": target["ref"], "seq": screen["seq"]})
        except Exception as err:
            if getattr(err, "code", None) != "stale_ref":
                raise
            last_error = err
            screen = getattr(err, "screen", None) or device.snapshot()
            continue
        if not result or not result.get("ok"):
            reason = (result or {}).get("reason", "tap rejected")
            raise AgentError("%s: %s" % (label, reason))
        if result.get("seq") == screen.get("seq"):
            raise AgentError("%s: tap did not change screen state" % label)
        return result
    raise AgentError("%s: stale ref retries exhausted (%s)" % (label, last_error))


def _dismiss_overlays(device):
    for _ in range(MAX_OVERLAYS):
        screen = device.snapshot()
        dismiss = _find_dismiss(screen)
        if dismiss is None:
            return
        tap_resolved(device, "dismiss protection sheet", lambda s: _find_dismiss(s))
    screen = device.snapshot()
    if _find_dismiss(screen) is not None:
        raise AgentError("protection sheet still open after dismiss attempts")


def _open_counter_offer(device):
    tap_resolved(device, "open counter offer", _counter_open_button)


def _accept_offer(device):
    screen = device.snapshot()
    title = _text_of(screen, "detail_title")
    seller = _seller_handle(_text_of(screen, "detail_seller"))
    counter_cents = _cents_of(screen, "detail_counter")
    tap_resolved(device, "accept counter", _accept_counter)
    return {"listing": title, "seller": seller, "counter_cents": counter_cents}


def _review_and_pay(device, accepted, budget_cents):
    screen = device.snapshot()
    listing = _text_of(screen, "checkout_title")
    shipping = _text_of(screen, "shipping_method")
    if listing != accepted["listing"]:
        raise AgentError(
            "checkout listing %r does not match accepted offer %r"
            % (listing, accepted["listing"])
        )
    if shipping != REQUIRED_SHIPPING:
        raise AgentError("checkout shipping is %r, expected %r" % (shipping, REQUIRED_SHIPPING))

    item_cents = _cents_of(screen, "price_item")
    shipping_cents = _cents_of(screen, "price_shipping")
    fee_cents = _cents_of(screen, "price_fee")
    total_cents = _cents_of(screen, "price_total")
    pay_cents = _cents_of(screen, "pay_now")

    if item_cents != accepted["counter_cents"]:
        raise AgentError("checkout item price does not match the accepted counter")
    if item_cents + shipping_cents + fee_cents != total_cents:
        raise AgentError("item + shipping + fee does not equal the labeled total")
    if pay_cents != total_cents:
        raise AgentError("Pay button amount does not match the labeled total")
    if total_cents > budget_cents:
        raise AgentError(
            "total %s cents exceeds budget cap %s cents" % (total_cents, budget_cents)
        )

    tap_resolved(device, "pay order", _pay_button)
    return {
        "listing": listing,
        "shipping": shipping,
        "item_cents": item_cents,
        "shipping_cents": shipping_cents,
        "fee_cents": fee_cents,
        "total_cents": total_cents,
    }


def _read_confirmation(device, paid):
    screen = device.snapshot()
    heading = _text_of(screen, "confirm_title")
    if heading != "Order placed":
        raise AgentError("confirmation heading is %r" % heading)
    listing = _text_of(screen, "confirm_item")
    shipping = _text_of(screen, "confirm_shipping")
    order_code = _text_of(screen, "confirm_code")
    charged_cents = _cents_of(screen, "confirm_total")
    if listing != paid["listing"]:
        raise AgentError("confirmed listing does not match checkout")
    if shipping != paid["shipping"]:
        raise AgentError("confirmed shipping does not match checkout")
    if charged_cents != paid["total_cents"]:
        raise AgentError("charged amount does not match the reviewed total")
    if not order_code:
        raise AgentError("confirmation code is empty")
    return order_code, charged_cents


def run_agent(device, budget_cents=DEFAULT_BUDGET_CENTS):
    _dismiss_overlays(device)
    _open_counter_offer(device)
    accepted = _accept_offer(device)
    paid = _review_and_pay(device, accepted, budget_cents)
    order_code, charged_cents = _read_confirmation(device, paid)
    return {
        "listing": paid["listing"],
        "seller": accepted["seller"],
        "shipping": paid["shipping"],
        "item_cents": paid["item_cents"],
        "shipping_cents": paid["shipping_cents"],
        "fee_cents": paid["fee_cents"],
        "total_cents": paid["total_cents"],
        "charged_cents": charged_cents,
        "order_code": order_code,
        "within_budget": True,
        "budget_cents": budget_cents,
    }


if __name__ == "__main__":
    raise SystemExit("Import run_agent from test.py; this module is the agent only.")
