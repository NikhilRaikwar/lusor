# OfferLane counter-offer checkout

## App and flow

OfferLane (`com.example.offerlane`) is a fictional peer-to-peer camera resale app. The buyer already has a seller counter sitting in the offers inbox. The agent dismisses a protection-plan sheet, opens the row whose status is `Counter received`, accepts that counter, keeps `Tracked insured` shipping, and pays only when the labeled total is at or under a $280.00 cap.

Five screens: inbox under the Protect sheet, inbox, offer detail, checkout review, order placed.

The agent returns listing, seller, shipping, item/shipping/fee/total cents, charged cents, order code, and the budget check. Base fixture values are Northwind 35mm body, seller `dockside_cam`, $246.00 + $18.50 + $4.25 = $268.75, code `OL-4K82M`.

## Failure modes modeled

1. `overlay_modal` (`seq 1`): the OfferLane Protect sheet covers the inbox. Taps on `Open offer` are intercepted until `Not now` (`sheet_dismiss`) is used. `Add Protect` is a paid upsell and is rejected.
2. `stale_ref` (`seq 1` to `seq 2`): dismissing the sheet removes the modal nodes, so inbox refs move. A cached `Open offer` ref from `seq 1` is stale on `seq 2`.
3. `duplicate_label` (`seq 2` and `seq 4`): three inbox rows share the label `Open offer`. Checkout also has two `Choose` shipping buttons. The agent matches the inbox button to the row whose status is exactly `Counter received`, using vertical bounds rather than list index.
4. `disabled_control` (`seq 2`, `seq 3`, `seq 4`): the lookalike `Northwind 35mm body kit` row has `Open offer` disabled, `Accept original ask` is disabled, and overnight `Choose` is disabled.
5. `price_parsing` (`seq 4`): original ask `$265.00`, `You save $19.00`, and `Protect plan $12.00` sit above the real item, shipping, fee, and total rows. The first dollar figure on the screen is not the amount to pay.

A prefix match on `Northwind 35mm body` would also hit the kit listing. The lookalike is expired, so the status check is what keeps the agent on the live counter.

## Agent strategy

- Take a fresh snapshot before every tap. Resolve the control from that snapshot and tap `{ref, seq}`. If the device reports `stale_ref`, re-resolve on `err.screen` and retry.
- Dismiss the sheet through `sheet_dismiss` only.
- Pair each `offer_title` with the `offer_status` and `offer_open` whose vertical centers fall on the same row. Open only the enabled button on the `Counter received` row.
- On detail, read the listing, seller, and counter from labeled fields, then tap `accept_counter`.
- On checkout, require the same listing and `Tracked insured`. Read item, shipping, fee, and total from their resource ids as integer cents. Check item + shipping + fee = total, Pay amount = total, and total <= budget cap before tapping Pay.
- On confirmation, require `Order placed`, the same listing and shipping, a non-empty code, and a charged amount equal to the reviewed total.

Wrong taps (Protect upsell, Baylight flash, local pickup, decline) fail the simulated device, so the run cannot succeed by probing buttons.

## Shifted-ref test

`test.py` runs the agent twice.

- Base `screens.json`: expects `OL-4K82M` and `26875` cents.
- Shifted copy: inserts a notice banner on the inbox, detail, and checkout screens, pushes later bounds down, and renumbers `e0..eN`. Listing names become `Harbor 50mm lens` / `Harbor 50mm lens kit`, the seller becomes `quay_glass`, prices become `$198.00 + $14.00 + $3.75 = $215.75`, and the code becomes `OL-9Q17P`. The enabled inbox `Open offer` ref is no longer `e6`.

A third check lowers the cap to one cent under the base total and asserts the agent refuses to pay.

## Data

Listing names, seller handles, prices, and order codes are fictional. The fixture has no personal data, addresses, or payment details.
