# Broker reads by voice (plan item P.6)

Date: 1 January 2027. Status: draft, awaiting the owner's approval. Builds on [broker holdings](../../design/2026-12-31-broker-holdings-design.md).

## Intent

The owner asks about their Upstox and Zerodha accounts in their own words (English, Hindi or Hinglish) and Friday reads the answer from the broker. The reason (to check the account without opening the broker apps) is our reading, not stated by the owner.

## Non-goals and limits

* Nothing places, changes or cancels an order, GTT or alert. No money moves. No logout, no order permissions.
* No market data (quotes, history, option chains, instrument search). Price alerts keep their own quote call.
* Stock holdings stay with "sync upstox" / "sync zerodha".
* Broker data goes to no model, local or cloud, is never logged or stored, and none is in the repository.

## What can be asked

| Topic | Upstox call | Zerodha call |
|---|---|---|
| funds and margin | `get-funds-margin` `{}` | `portfolio` `{"mode": "margins"}` |
| positions | `get-positions` `{}` | `portfolio` `{"mode": "positions", "limit": 500}` |
| margin-funded positions | `get-mtf-positions` `{}` | none |
| today's orders | `get-order-book` `{}` | `orders` `{"mode": "list", "limit": 500}` |
| today's trades | `get-trades` `{}` | `orders` `{"mode": "all_trades", "limit": 500}` |
| mutual fund holdings | `get-mf-holdings` `{}` | `mutual_funds` `{"mode": "holdings"}` |
| mutual fund orders | `get-mf-order-book` `{"records": 30}` | none |
| SIPs | `get-mf-sips` `{"records": 30}` | none |
| IPOs open or upcoming | `get-ipos` `{"status": "open" or "upcoming", "records": 30}` | none |
| one IPO's dates and lot | `get-ipos`, then `get-ipo-details` `{"ipoId": <from that list>}` | none |
| my IPO applications | `get-ipo-orders` `{"records": 30}` | none |
| GTT orders (listing) | none | `gtt` `{"mode": "list", "limit": 500}` |
| price alerts at the broker (listing) | none | `alerts` `{"mode": "get"}` |
| profile (name and exchanges only) | `get-profile` `{}` | `portfolio` `{"mode": "profile"}` |

Left out (our call): the other reads of one item by its id (`get-order-details`, `get-order-history`, `get-order-trades`, `get-mf-order-details`, `get-ipo-order-details`, Zerodha `orders` history and trades). An id cannot be spoken, and the list reads already carry each item's status.

## Approaches

Decided by the owner: **the local model picks** (free speech), not fixed phrases. Handing the account data to the model to answer any question was ruled out: wrong figures, and the data would enter its context.

For where the model picks (our call):

1. Add broker tools to the existing picker (`intent.py`). Least code, but it runs after portfolio chat and memory, which would take sentences such as "my positions" first, and about a dozen more tools may spoil its present picks.
2. **Chosen:** a separate broker picker, asked early and only when the sentence has an account word. Present picks are untouched. A sentence with no account word is never recognised.

## How one request runs

1. Personal computer only, no question of Friday's open, and the sentence has an account word (a broker name, funds, margin, balance, paisa, position, order, trade, mutual fund, SIP, IPO, GTT, alert, profile, and their Hindi forms).
2. Gemma on this PC (llama-server) gets only the sentence and one tool, `read_broker(topic, broker, name)`. `topic` is from the table, or `change` for a request to buy, sell, cancel or move money. `broker` is `upstox`, `zerodha` or `any`. `name` is the IPO's name. No tool call means the sentence goes on as usual.
3. `change` gets the fixed line "I can only read your broker account." 
4. Otherwise: the Windows Hello unlock, then the sign-in if that broker has no live token (as for the holdings sync), then the read, in the background.
5. Fixed code writes the answer. It is shown as private lines and spoken when Friday is idle and not muted. A long list is spoken as a count and the first three; all rows are shown.

Which broker, when none is named: the only one that has the topic; otherwise every signed-in one; otherwise Friday says to name Upstox or Zerodha.

Cases:

* Model not loaded or no reply: with a broker named, "I can't work out which broker read you mean right now." Without, the sentence goes on as usual.
* "Understand other wordings" turned off: a fixed line says broker reads need it.
* A topic the named broker lacks ("zerodha IPOs"): say so and name the broker that has it.
* An answer whose shape Friday does not know: "Zerodha sent something I couldn't read." Nothing from it is shown.
* An empty list is said as empty. Locked again during the sign-in: nothing is said from the data.
* One background broker task at a time, shared with the sync.

## Safety

The guard is the allow-list in `brokers.py`, because a Zerodha sign-in can place orders. Each read is an entry of broker, exact tool name and exact arguments. Only these may vary, each checked for type and range: a page number (`from`, `page_number`), the IPO `status` (two values) and `ipoId` (a slug of `a-z 0-9 -` taken from the list just read). Anything else raises before a request is made. The model's words never reach a broker: its `topic` and `broker` are looked up in our table.

## Parts

* `brokers.py`: the read table, the wider allow-list, one `fetch_read(broker, topic)`.
* `broker_ask.py` (new): the account words and the picker.
* `broker_answers.py` (new, pure): rows to the sentences and shown lines, Hindi and English.
* `server.py`: one branch before portfolio chat, and the background task.
* `spikes/broker_shape_spike.py` (new): run by the owner; makes each read and prints only field names and value types, never values.

## Open risk

The tool lists give the arguments, not the shape of the answers. The first build step is the shape script, so the answer code is written against real field names; tests use made-up data in those shapes.

## Testing

Tests come first, with fake brokers and a fake picker: every allow-list entry, every refused variation (order modes, extra arguments, bad ids), each formatter including empty and unknown shapes, the private handling (nothing logged or stored, nothing said when locked). A list of English, Hindi and Hinglish phrases scores the picker against the real Gemma by hand, including order requests that must give `change`, and joins the benchmark suite. The live try stays with the owner as a new row in the plan.
