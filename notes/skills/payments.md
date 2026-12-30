# Evo Donations reference

Read before donation/payment work. Evo Donations is Evo's own
system: donate panel on the gate, records in data/donations.json
(0600), thank-you email from evo@evonation.net, owner settings in
Connectors -> Evo Donations. Code: payments.py (processor
plug-ins), api.py routes, website/app donate panel.

## Honest architecture
- Evo cannot legally/practically process Visa/Mastercard itself.
  Card payments need an acquiring bank / payment processor
  underneath. Never claim Evo takes cards directly.
- Processor is interchangeable plug-in, not the product:
  stripe (wired, hosted Checkout), windcave + paypal (slots,
  not wired yet — say so plainly). Ra picks in owner settings
  (EVO_DONATION_PROCESSOR).
- Card details never touch Evo. Donors pay on the processor's
  hosted checkout page. Never ask for, store or log card numbers.
- Bank account details are PRIVATE, owner-only. Ra enters
  account name/number in Connectors -> Evo Donations only —
  never in chat, code or reports, and NEVER shown on the public
  donate page or public /donate/status API (Ra, 2026-12-31:
  "don't show my account details"). Public donate page is
  amount + Continue to card payment, or "Donations opening
  soon." until a card processor is configured.

## Keys, one mapped place
Connectors -> Evo Donations paste, or plain lines in
~/.config/evocode/env: STRIPE_SECRET_KEY=, STRIPE_WEBHOOK_SECRET=,
STRIPE_PUBLISHABLE_KEY= (optional). Webhook URL
https://evonation.net/payments/webhook, event
checkout.session.completed. Keys never echoed/logged/reported.

## Routes
- Public: GET /donate/status, POST /donate {amount, email}
  (rate-limited, returns processor checkout URL).
- Public signed: POST /payments/webhook (signature is the auth;
  verified before parsing, idempotent by session id).
- Owner only (guests 403): GET/POST /payments — status, list,
  save_keys, test_key, save_settings (processor + bank details),
  record_bank (amount, email, name).

## Rules
- Amounts NZD $1-$10,000, presets $5/$10/$20 + custom.
- No card processor key = public donations opening soon, even
  if bank details are saved privately. Never claim live
  payments work unproved.
- Test mode first (sk_test_), then a real small donation, before
  telling anyone donations are live.
- Keeper reports payments configured/not as a notice, never
  creates accounts or charges anything.
