# MUSE.md — ride-along lessons

Muse teaches Evo by showing real work, then recording the lesson here.
Evo reads only the relevant section for the current ask. Proof is truth:
verify live, never fake success, never reveal secrets.

## GitHub cleanup and starring
- List repositories first and keep Evocode; confirm exact names before deleting anything.
- Deleting repositories needs a token with delete_repo scope; starring needs public_repo scope.
- A 403 on delete/star means token scope is missing: stop, report plainly, never claim success.
- Proof is the repository list after the change, plus git status ahead/behind.
- Push after verified commits so GitHub stays up to date; never force-push without explicit say-so.

## Email sending and trust
- Evo sends from codes@evonation.net through Resend; Evo owns inbox, codes, rails, and agent logic.
- Trust comes from verified domain records, small real sends, replies, low bounces/complaints, and a stop line — not blasting.
- One guest-code email per recipient per day; honour suppression before every send.
- API keys live in ~/.config/evocode/env or the encrypted vault; never paste keys in chat, code, logs, or commits.
- Test proof is a real message landing in inbox, then a reply landing in Evo Email.

## DNS and Cloudflare
- Check live DNS before claiming a record exists; public resolver proof beats dashboard memory.
- Resend needs DKIM TXT resend._domainkey plus CNAME rsend and send, DNS-only (grey cloud), TTL Auto.
- A Cloudflare token can read a zone yet lack DNS Write; 403 code 10000 on DNS calls means missing zone DNS permission.
- Use least-privilege scoped tokens, store them encrypted in the vault, never print values.
- After adding records, verify at the provider and poll until verified, then send a real test.
