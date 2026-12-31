# Holdings from a broker: Upstox first

Date: 31 December 2026. Status: approved by the owner on 31 December 2026. Build plan: 2026-12-31-upstox-sync-plan.md. **Built in v0.2.100** for Upstox and Zerodha; not yet run live.

## Intent

Read holdings from the broker instead of typing them or parsing mail, where a broker allows it.

## Tested

`phase1/spikes/upstox_mcp_spike.py`, run by the owner: Friday registered herself, the owner signed in, and `get-holdings` returned the holdings. Fields include `isin`, `quantity`, `t1_quantity`, `average_price`, `trading_symbol`, `exchange`, `company_name`, `last_price`. No demat account number is among them. The server also offers other `get-` tools; no order-placing tool was listed. Upstox refuses Python's default User-Agent.

## Approaches

1. **Sync when asked (chosen, proposed).** "Sync Upstox" opens the sign-in if needed, reads once, shows the changes, saves on yes.
2. Sync by itself each morning. Needs a sign-in page opening unasked, most days.
3. Never save; ask the broker at each question. Nothing is answered when signed out.

## Behaviour

* Friday's code is the client. Only `get-holdings` is ever called, by exact name. Every request goes to `mcp.upstox.com`.
* Needs the Hello unlock. The token is kept in memory only; after a restart or expiry the owner signs in again.
* The holdings are filed under an account named "Upstox". Quantity is `quantity` plus `t1_quantity` (check the meaning against Upstox's documents before building).
* Friday reads the changes back (added, changed, gone) in the chat and saves only on yes.
* The broker wins for its own account: it replaces what was typed there. A typed holding of the same share under a four-digit account is listed, and Friday asks whether it is this same account; yes removes the typed one.
* ISIN and symbol come from the broker, so no "Do you mean" question. A symbol the sheet cannot price is shown as "unavailable".
* Average price from the broker becomes the buy price. Sell targets and watch levels stay the owner's.
* Answers say "Upstox holdings as of <date, time>".
* Data goes to no model other than the local one, and to no cloud service apart from the existing quote sheet (symbols) and Drive backup.

## Later, not in this design

* ~~Zerodha~~ (built in v0.2.100). Groww: not feasible for now (it asks for a client secret).
* CDSL mail (stage 3 plan) only to follow companies for news and price alerts, never for quantities or portfolio status (owner, 31 December 2026).

## Before ship

Done: the privacy page wording for the broker connection is published (`gh-pages` commit `5433556`).
