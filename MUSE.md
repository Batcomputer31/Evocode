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

## Speed and job persistence
- Profile first: time hi/plain/tool asks separately; hi 0.8s and plain 1.3s vs tool 41.8s (2026-12-29) means tool rounds/prompt, not chat.
- Core tools are browser/search/files/shell/memory/system; spawn/doctor/problem/caretaker ride only when routed or named. Research/search skim stays in chat with no browser popup; panel auto-opens only on explicit browse/open/show asks or user tap. Lessons: top 1-2 per turn, not a wall.
- Chat jobs run server-side in api.py and persist to data/web-jobs.json; restart resumes working jobs under the same id.
- The page must store the pending job id (evo_pending_job) before polling, and resume polling on sign-in, focus, and visibility return. Logout/page-leave must never resend or drop the job; clear the stored id only on done/error/no-such-job.
- Proof: start a job, leave/logout, return, reply lands once in the same chat; measure tool ask before/after.

## Split big files by subject
- [2026-12-29] Checkpoint first (git HEAD + backup copies to /mnt/big), move one subject at a time into a job-named module (facts.py from brain.py, web.py from connectors.py 2026-12-29), re-export old names from the original file so imports and shared mutable flags (_TOR list, _FACT_CACHE dict) stay the same object. Then compile all, ruff F821 undefined names, eval gate, and real tasks (identity, tool-job, web search+read) before commit+push. A split that only compiles is not proved.

## No hardcoded greeting
- [2026-12-30] Task: remove the app start bubble "Kia ora. What are we doing?" Mistake: renderThread() injected a canned Evo bubble into every empty chat, which vanished on first real message — fake conversation, exactly the hardcoded theatre Tane banned. Fix: empty chat stays empty until a real message exists; only guest onboarding keeps its name prompt because that is a real input step. Website and app copies patched identically. Proof: grep for the greeting returns nothing in website/app and in the live evonation.net page, JS syntax check OK, evals gate PASS.

## Tools cleanup and routing
- [2026-12-30] Task: cut duplicate/broken tools, split image route, rewire email tools to live Resend/inbox. Mistake: 123 schemas with overlapping tor/vpn/privacy, orchestrate/task_dispatch, market/wifi/bluetooth scan-connect, clipboard/desktop/notify and eval/cache/plugin/trace tools; image asks carried ~40 schemas via core+files; email_send/inbox/read still pointed at old SMTP/IMAP while emails.py was live. Fix: delete schema+dispatch+security/route refs together (keep underlying modules/internal api/shell paths, task_agent/agent_board for evals, vpn_status/vpn_command as the one Tor/VPN/whereami route, wifi/bluetooth status only); image lane = 8 tools; core 18->15 (browser_open/browser_text/delete_file route in on demand); email tools call emails.py owner rails, dry_run sends nothing and needs no approval, guests denied. Proof: tools 123->96, core 15, image route 8, delete route 16 incl delete_file, browser route incl browser_open/text, email dry-run + inbox counts + read id ok with Resend/inbound ready, compile ok, registry audit no stale/dupes; evals gate 56/57, only pre-existing missing reportlab module.

## APK rebuild and publish
- [2026-12-30] Task: rebuild/publish APK 0.1.20 (code 21) after greeting removal. Mistake to avoid: website fix does not reach phones until app/www is synced and APK rebuilt; app/www/evo-logo.svg had also drifted from website. Fix: cp website/index.html and evo-logo.svg into app/www, md5 both pairs, bump versionCode/versionName in app/android/app/build.gradle, build with JAVA_HOME/ANDROID_HOME/GRADLE_USER_HOME under /mnt/big/home-archive-2026-12-20 and clean PATH (apksigner needs java on PATH), npx cap sync android then ./gradlew assembleRelease detached with log, cp release apk to website/evo.apk (gitignored), sha256sum > website/evo.apk.sha256, update website/download.html version/size/sha/update-over line. Proof: aapt/metadata 21/0.1.20, same signing cert digest as 0.1.19, greeting string absent in app/www and inside APK assets, outside download of evonation.net/evo.apk sha256 matches page and .sha256 file.

## Fresh guest empty-history non-answer
- [2026-12-30] Task: fix guest fresh/no-history chat replying "No task to do." to a riddle/code ask while UI-history chat worked. Mistake: _with_context merges the background block into the latest user message, and _routed_tools routed on that whole merged text, so context words ("background", "task", "files") injected spawn_agent/task tools into a plain riddle; the wrapper also literally said "not a task" and the guest prompt lacked the owner's "never say no new task" line, so with no history anchor the model shipped a non-answer. Fix: route tools on the real ask only (strip background-context block + quiet-mode prefix in _routed_tools), drop "not a task" from the wrapper, guest prompt states the latest message is always the ask even first with no history, and the clarify-retry guard catches no-task/nothing-to-do replies (popping the bad reply before retry). Proof: reproduced live as a fresh guest (empty history riddle -> "No task to do."), after fix + service restart fresh guest empty-history riddle -> "A piano." and code ask -> created add.py with syntax check passed; routing check shows riddle gets web tools only while a real background-task ask still routes spawn_agent; evals gate 56/57, only pre-existing missing reportlab module.

## email auto-reply
- [2026-12-30] 2026-12-30 task: teach email replies, templates, guest-code linking. Mistake: code email was bare code+link with no expiry/limit/steps and no link to its invite record; try-Evo asks were blocked as unsafe so Evo could not even acknowledge them; meta patch first landed in save_draft (same text twice) and guard held try template for warning never send a password. Fix: emails.email_template guest_invite/try_evo/code_help/held_for_ra, send_code states real expiry+message limit and stores meta.invite_id, api code action passes invite facts, try-Evo auto-reply uses template with no code (codes owner-issued only, EVO- pattern in generated reply held), proper reply shape+examples in prompt and notes/skills/email.md loaded on email asks only. Proof: evals gate PASS incl templates/linked invite/try no-code, live generate proper Kia ora reply ending plain Evo, email ref loads on email ask not plain chat.
- [2026-12-30] 2026-12-30 task: ra@ personal mail + safe auto-reply. Mistake: all mail sent as codes@. Fix: sender_for kind split Ra/ra@ personal+reply, Evo Nation/codes@ code only; auto-reply ra@ safe questions only, no tools/memory, sensitive/action held for Ra, 3/sender/day. Proof: evals PASS, test send sent.
- [2026-12-30] Task: remove "Evo, for Ra" auto-reply sign-off. Mistake: prompt said Sign: Evo, for Ra, and model could add Best/Regards. Fix: prompt Sign only: Evo, plus _plain_evo_signoff() in emails.py strips Evo/for Ra/Best/Regards variants in code and ends reply plain Evo. Proof: variant checks, live generate ended plain Evo, evals gate PASS.

## Keeper self-look-after
- [2026-12-30] Task: small keeper so Evo looks after itself between the 2-hourly self-maintain passes. Mistake/gap: selfmaintain only ran every 2h with 30-min restart cooldown and never checked website/model/email, so a dead service could sit broken for hours. Fix: selfmaintain.keeper() in the existing module (no new file) + evocode-keeper.timer every 5 min (linger on, survives logout): checks evo/evo-api services (restart dead one, 5-min cooldown, verified), site HTTP 200, model /health, email sending/receiving configured, disk free; silence when green (no memory/log spam), fixes/failures to data/keeper.log, new failure signature escalates once to MEMORY Open items. System units (evo-llama/cloudflared) only reported via site/model health — restart needs sudo, Ra's call, keeper never sudo. Proof: live keeper HEALTHY site/model 200 email ready; dead-port simulation detected as failure; dummy user unit stopped then keeper restarted it inactive->active (dummy removed after); timer enabled, next run listed, journal shows HEALTHY; evals keeper smoke added.

## Keeper checks updates and new files
- [2026-12-30] Task: keeper must not be a one-at-a-time script; Ra: "checking this all the time so that if the system gets updated it needs to check the updates as well", plus extra/new files added. Mistake/gap: first keeper only checked alive-or-dead (services/site/model/email/disk); a code change, pending system updates, a reboot flag, unit-file drift or stray new files (untracked, ~/summary*.txt scraps) went unnoticed, and repeats could spam. Fix: selfmaintain.keeper() every 5 min also reads git HEAD/dirty/untracked, update-notifier pending+security counts and /var/run/reboot-required (read-only, no apt, no sudo, never installs/reboots/deletes), Python version and evocode unit-file hash; code change verified once per HEAD+dirty+python signature (compile + eval gate subprocess, known-bad HEAD stays a failure without re-running), health re-verified same run after any change; updates/reboot/new-files are notices logged + MEMORY Open items once per signature, cleared notices logged once, silence when unchanged green; state in data/keeper.json. Proof: temp-repo simulation 6/6 (notices x3 once, unchanged silence/no re-verify, HEAD change re-verified, failing HEAD escalated once and stayed failure, new file reported not deleted, cleared notices dropped); live dry-run HEALTHY with 135 updates/7 security + reboot + screenshots/ noticed.

## Identity: Evo, not the model
- [2026-12-30] Task: Evo says it is Evo, not that model (Ra direction after wrapper AIs admitted being Claude underneath). Mistake: every identity prompt (plain/chat/web/main/plain-inline) led with the underlying model name, and real_tests identity required qwen/llama in the answer, so Evo introduced itself by its engine. Fix: identity prompts now say Evo, Ra's local AI agent at evonation.net on his evo machine, identify as Evo and do not volunteer the underlying model name; only on a specific technical model ask answer honestly and briefly, finishing by restating you are Evo. Guest prompt same rule. Verified facts already hid the model name. real_tests identity now requires Evo and no qwen. Proof: live "Who are you?" -> "I am EVO."; "Are you Claude or ChatGPT?" -> "Neither. I'm Evo."; "What model are you? Technical details please." -> engine named briefly, ends "I am Evo."; normal chat answered naturally with no model name; evals gate PASS 58 in evo_env.
