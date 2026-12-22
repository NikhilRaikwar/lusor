#!/usr/bin/env python3
"""Run the OfferLane agent on the base fixture and a shifted-ref mutation."""

from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

sys.dont_write_bytecode = True

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from solution import AgentError, run_agent  # noqa: E402

PUBLIC_FIELDS = ("ref", "text", "desc", "res", "bounds", "clickable", "enabled")


class StaleRefError(Exception):
    def __init__(self, ref, current_seq, screen, detail):
        super().__init__(
            'StaleRefError: %s; re-resolve against err.screen and retry' % detail
        )
        self.code = "stale_ref"
        self.ref = ref
        self.current_seq = current_seq
        self.screen = screen


class SimulatedDevice:
    def __init__(self, fixture):
        self.fixture = copy.deepcopy(fixture)
        self.screens = {screen["seq"]: screen for screen in self.fixture["screens"]}
        self.seq = self.fixture["screens"][0]["seq"]
        self.last_read_seq = None
        self.history = []
        self.failed_taps = 0

    def _raw(self):
        return self.screens[self.seq]

    def public_screen(self):
        raw = self._raw()
        device = self.fixture.get("device") or {}
        return {
            "seq": raw["seq"],
            "name": raw["name"],
            "app": self.fixture["app"],
            "width": device.get("width"),
            "height": device.get("height"),
            "elements": [
                {key: copy.deepcopy(el[key]) for key in PUBLIC_FIELDS} for el in raw["elements"]
            ],
        }

    def snapshot(self):
        self.last_read_seq = self.seq
        self.history.append({"action": "snapshot", "seq": self.seq})
        return self.public_screen()

    def _stale(self, target, detail):
        self.failed_taps += 1
        self.last_read_seq = self.seq
        self.history.append(
            {"action": "tap", "ok": False, "seq": self.seq, "error": "stale_ref", "target": target}
        )
        raise StaleRefError(target.get("ref"), self.seq, self.public_screen(), detail)

    def _fail(self, target, reason):
        self.failed_taps += 1
        self.history.append(
            {"action": "tap", "ok": False, "seq": self.seq, "reason": reason, "target": target}
        )
        return {"ok": False, "seq": self.seq, "reason": reason}

    def tap(self, target):
        if not isinstance(target, dict):
            raise TypeError("tap(target) requires an object")
        raw = self._raw()
        ref = target.get("ref")
        seq = target.get("seq")
        if seq != self.seq or self.last_read_seq != self.seq:
            self._stale(
                target,
                'ref "%s" is from seq %s, current seq is %s' % (ref, seq, self.seq),
            )
        element = next((el for el in raw["elements"] if el.get("ref") == ref), None)
        if element is None:
            self._stale(target, 'ref "%s" does not exist on seq %s' % (ref, self.seq))

        if raw.get("modalOpen") and not element.get("onModal"):
            return self._fail(target, "protection sheet intercepted tap")
        if element.get("penalty"):
            return self._fail(target, "wrong action (%s) on %r" % (element["penalty"], element.get("text")))
        if not element.get("enabled"):
            return self._fail(target, "%r is disabled" % element.get("text"))
        if not element.get("clickable"):
            return self._fail(target, "%r is not clickable" % element.get("text"))
        if "next" not in element:
            return self._fail(target, "tapping %r has no effect here" % element.get("text"))

        seq_before = self.seq
        self.seq = element["next"]
        self.last_read_seq = None
        self.history.append(
            {
                "action": "tap",
                "ok": True,
                "seq_before": seq_before,
                "seq_after": self.seq,
                "ref": ref,
                "res": element.get("res"),
                "text": element.get("text"),
            }
        )
        return {"ok": True, "seq": self.seq}


def load_fixture():
    return json.loads((HERE / "screens.json").read_text(encoding="utf-8"))


def _renumber(screen):
    for index, element in enumerate(screen["elements"]):
        element["ref"] = "e%d" % index


def _shift_bounds(screen, delta_y):
    for element in screen["elements"]:
        left, top, right, bottom = element["bounds"]
        element["bounds"] = [left, top + delta_y, right, bottom + delta_y]


def _insert_banner(screen, app, text):
    banner = {
        "ref": "e0",
        "text": text,
        "desc": "Inbox notice",
        "res": "%s:id/notice_banner" % app,
        "bounds": [48, 168, 1032, 208],
        "clickable": False,
        "enabled": True,
    }
    _shift_bounds(screen, 96)
    screen["elements"].insert(0, banner)
    _renumber(screen)


def _replace_text(screen, res_suffix, new_text, app):
    want = "%s:id/%s" % (app, res_suffix)
    found = 0
    for element in screen["elements"]:
        if element.get("res") == want:
            element["text"] = new_text
            found += 1
    if found == 0:
        raise AssertionError("mutation could not find %s on %s" % (res_suffix, screen["name"]))


def mutate_fixture(base):
    fixture = copy.deepcopy(base)
    app = fixture["app"]
    listing = "Harbor 50mm lens"
    kit = "Harbor 50mm lens kit"
    seller = "Seller quay_glass"
    ask = "$220.00"
    counter = "$198.00"
    save = "$22.00"
    item = "$198.00"
    shipping = "$14.00"
    fee = "$3.75"
    total = "$215.75"
    code = "OL-9Q17P"

    screens = {screen["seq"]: screen for screen in fixture["screens"]}

    for seq in (1, 2):
        screen = screens[seq]
        titles = [el for el in screen["elements"] if el["res"].endswith("/offer_title")]
        opens = [el for el in screen["elements"] if el["res"].endswith("/offer_open")]
        titles[0]["text"] = kit
        titles[1]["text"] = listing
        opens[0]["desc"] = "Open offer for %s" % kit
        opens[1]["desc"] = "Open offer for %s" % listing

    detail = screens[3]
    _replace_text(detail, "detail_title", listing, app)
    _replace_text(detail, "detail_seller", seller, app)
    _replace_text(detail, "detail_ask", "Original ask %s" % ask, app)
    _replace_text(detail, "detail_counter", "Counter %s" % counter, app)

    checkout = screens[4]
    _replace_text(checkout, "checkout_title", listing, app)
    _replace_text(checkout, "price_ask", "Original ask %s" % ask, app)
    _replace_text(checkout, "price_save", "You save %s" % save, app)
    _replace_text(checkout, "price_item", "Item %s" % item, app)
    _replace_text(checkout, "price_shipping", "Shipping %s" % shipping, app)
    _replace_text(checkout, "price_fee", "Service fee %s" % fee, app)
    _replace_text(checkout, "price_total", "Total %s" % total, app)
    _replace_text(checkout, "pay_now", "Pay %s" % total, app)

    confirm = screens[5]
    _replace_text(confirm, "confirm_item", listing, app)
    _replace_text(confirm, "confirm_code", code, app)
    _replace_text(confirm, "confirm_total", "Charged %s" % total, app)

    _insert_banner(screens[2], app, "Counters refresh every few minutes")
    _insert_banner(screens[3], app, "Seller replied from a saved thread")
    _insert_banner(screens[4], app, "Tracked insured is selected for this order")

    fixture["screens"] = [screens[seq] for seq in sorted(screens)]
    return fixture, {
        "listing": listing,
        "seller": "quay_glass",
        "shipping": "Tracked insured",
        "item_cents": 19800,
        "shipping_cents": 1400,
        "fee_cents": 375,
        "total_cents": 21575,
        "charged_cents": 21575,
        "order_code": code,
        "within_budget": True,
        "budget_cents": 28000,
    }


def _assert_equal(actual, expected, label):
    if actual != expected:
        raise AssertionError("%s: expected %r, got %r" % (label, expected, actual))


def _successful_taps(device):
    return [step for step in device.history if step.get("action") == "tap" and step.get("ok")]


def run_case(fixture, expected):
    device = SimulatedDevice(fixture)
    result = run_agent(device, budget_cents=fixture.get("budgetCapCents", 28000))
    for key, value in expected.items():
        _assert_equal(result.get(key), value, key)
    _assert_equal(device.seq, 5, "final seq")
    _assert_equal(device.failed_taps, 0, "failed taps")
    taps = _successful_taps(device)
    _assert_equal(len(taps), 4, "successful tap count")
    _assert_equal(
        [step["seq_before"] for step in taps],
        [1, 2, 3, 4],
        "tap sequence",
    )
    return result


def main():
    base = load_fixture()
    base_expected = {
        "listing": "Northwind 35mm body",
        "seller": "dockside_cam",
        "shipping": "Tracked insured",
        "item_cents": 24600,
        "shipping_cents": 1850,
        "fee_cents": 425,
        "total_cents": 26875,
        "charged_cents": 26875,
        "order_code": "OL-4K82M",
        "within_budget": True,
        "budget_cents": 28000,
    }
    base_result = run_case(base, base_expected)
    print(
        "PASS: base run %s %s total_cents=%s"
        % (base_result["listing"], base_result["order_code"], base_result["total_cents"])
    )

    shifted, shifted_expected = mutate_fixture(base)
    inbox_open = [
        el
        for el in shifted["screens"][1]["elements"]
        if el["res"].endswith("/offer_open") and el["enabled"]
    ]
    if not inbox_open or inbox_open[0]["ref"] == "e6":
        raise AssertionError("shifted inbox did not renumber the enabled Open offer ref")
    shifted_result = run_case(shifted, shifted_expected)
    print(
        "PASS: shifted run %s %s total_cents=%s"
        % (
            shifted_result["listing"],
            shifted_result["order_code"],
            shifted_result["total_cents"],
        )
    )

    over_budget = copy.deepcopy(base)
    try:
        run_agent(SimulatedDevice(over_budget), budget_cents=26874)
        raise AssertionError("agent paid when total exceeded the budget cap")
    except AgentError:
        print("PASS: budget cap refused a total one cent over the limit")

    print("ALL TESTS PASSED")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as err:
        print("FAIL: %s" % err, file=sys.stderr)
        sys.exit(1)
