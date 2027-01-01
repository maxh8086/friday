# Broker reads by voice (plan item P.6)

Date: 1 January 2027. Status: approved by the owner on 1 January 2027; built, not yet tried live. Builds on [broker holdings](../../design/2026-12-31-broker-holdings-design.md).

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

1. Personal computer only, no question of Friday's open, no fixed command of Friday's matched (price alerts, sync, price source, portfolio change, memory, reminder, mail and calendar all win; the branch sits after them and before portfolio questions), and the sentence has an account word (a broker name, funds, margin, balance, paisa, position, order, trade, mutual fund, SIP, IPO, GTT, alert, profile, and their Hindi forms).
2. Gemma on this PC (llama-server) gets only the sentence and one tool, `read_broker(topic, broker, name)`. `topic` is from the table, or `change` for a request to buy, sell, cancel or move money. `broker` is `upstox`, `zerodha` or `any`. `name` is the IPO's name. No tool call means the sentence goes on as usual.
3. `change` gets the fixed line "I can only read your broker account." only when the sentence names Upstox or Zerodha; otherwise it goes on as usual. Alerts are read only when Zerodha is named, since "alerts" alone are Friday's own. 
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

## What each answer says (our call)

| Topic | Said (total first, then at most three rows) | Rows shown on screen |
|---|---|---|
| funds and margin | money available and margin used, per segment | the same |
| positions, margin-funded | how many are open and total profit or loss; three largest by value | symbol, quantity, average, last price, profit or loss |
| orders | how many done, waiting, rejected; rejected and waiting first | time, buy or sell, symbol, quantity, price, status, broker's reason |
| trades | how many; newest three | time, buy or sell, symbol, quantity, price |
| mutual funds | total current value; three largest | fund, units, value, profit or loss |
| MF orders, SIPs | how many; SIPs: next dates | fund, amount, date, status |
| IPOs | names open (or upcoming) | name, price band, lot, closing date |
| one IPO | price band, lot, closing, allotment and listing dates | the same |
| IPO applications | how many; each one's status and shares allotted | name, bid, status, allotted |
| GTT, alerts | how many active | symbol, trigger, quantity |
| profile | name and exchanges | the same |

Lists are read to the last page (up to 20 pages); if more remain, Friday says "at least". Neither the question nor the answer is stored or logged.

## Reply type: full, short or silent (owner, 1 January)

The owner can choose silent replies during office hours or when more than the owner's voice is in the room, and change the reply type by voice. It applies to broker answers and trigger news (our call: other replies of Friday's stay as they are).

| Type | Spoken | Shown |
|---|---|---|
| full (default) | the total and at most three rows | all rows |
| short | the total only | all rows |
| silent | nothing | all rows |

A silent answer is read in the chat (owner, 1 January): nothing is spoken, and all rows are there. It is not saved, so it is gone after a restart or a change of conversation; asking again reads it afresh.

* By voice, with fixed phrases in English, Hindi and Hinglish: "broker replies short" (or full, silent). The choice is kept. One request can carry it too: "upstox funds silent".
* Office hours are off until turned on, in Settings, with a start and end time (09:00 to 18:00, Monday to Friday, to begin with), or by voice: "silent in office hours". Inside them the type is silent.
* Inside office hours, a spoken change of type holds until those hours end. A word in the request holds for that request only.
* **Others in the room** is a second choice, off until turned on, in Settings or by voice: "silent when others are here". With it on, replies are silent for 10 minutes after Friday hears a voice that does not match the owner's voice print. She checks the speech the wake listening already picks up; only the time of the last such voice is kept, in memory. It needs the owner's voice to be learned, and says so if it is not.
* Its limits: someone who does not speak is not noticed, nothing is heard while wake listening is off, and a TV or radio may count as another voice (the reply is then silent, which is the safe side).
* A spoken change of type overrides this too, until 10 minutes pass with no other voice.
* The mute button still wins: muted is silent. The Windows Hello unlock is unchanged.

## Telling when a trigger executes (owner, 1 January)

The owner wants status only, never execution, and to be told once something executes, especially GTT triggers. Funds are told only when asked. Positions profit and loss is told when asked (our reading of "profit and loss track for open position", to be confirmed).

* Zerodha only: Upstox has no GTT or alert read.
* While a Zerodha sign-in is live and Friday is running, she reads `gtt` (list) and `alerts` (get) every 5 minutes from 9:15 to 15:30 on weekdays. No new sign-in page opens for this; the daily sign-in question Friday already asks for prices is also asked for this.
* She tells a change once: a GTT triggered, and then whether its order completed or was rejected; an alert triggered. With private items locked she says only "Zerodha has an update on your triggers", and gives the details after the Hello unlock.
* What was already told is remembered in memory only. On the first read after a sign-in she tells what triggered that day.
* A trigger that happens while Friday is off or signed out is told at the next sign-in the same day, and otherwise only when asked.
* A switch in Settings turns this off; on by default.

## Safety

The guard is the allow-list in `brokers.py`, because a Zerodha sign-in can place orders. Each read is an entry of broker, exact tool name and exact arguments. Only these may vary, each checked for type and range: a page number (`from`, `page_number`), the IPO `status` (two values) and `ipoId` (a slug of `a-z 0-9 -` taken from the list just read). Anything else raises before a request is made. The model's words never reach a broker: its `topic` and `broker` are looked up in our table.

## Parts

* `brokers.py`: the read table, the wider allow-list, one `fetch_read(broker, topic)`.
* `broker_ask.py` (new): the account words and the picker.
* `broker_answers.py` (new, pure): rows to the sentences and shown lines, Hindi and English.
* `server.py`: one branch before portfolio chat, and the background task.
* `spikes/broker_shape_spike.py` (new): run by the owner; makes each read and prints only field names and value types, never values.

## Open risk

The tool lists give the arguments, not the shape of the answers. The first build step is the shape script, so the answer code is written against real field names; tests use made-up data in those shapes. A list that is empty on the day of that run takes its field names from the broker's published API documents; if they turn out wrong, Friday says she couldn't read it.

## Testing

Tests come first, with fake brokers and a fake picker: every allow-list entry, every refused variation (order modes, extra arguments, bad ids), each formatter including empty and unknown shapes, the private handling (nothing logged or stored, nothing said when locked). A list of English, Hindi and Hinglish phrases scores the picker against the real Gemma by hand, including order requests that must give `change`, and joins the benchmark suite. Pass mark (our call): at least 90% right, every order request refused or ignored, and no ordinary sentence taken; short of that, we come back to the owner. The live try stays with the owner as a new row in the plan.

Before ship, the privacy page's broker wording is extended to funds, orders, mutual funds, IPOs and profile; the owner sees it and it is published only after a yes.

## Changes made while building

* The IPO list gives name, price band and closing date; the lot is in the one-IPO answer (the list has no lot).
* With a broker not named, a change request, "Understand other wordings" off or the model unavailable leave the sentence to go on as usual.
* A sentence that orders a change ("delete my GTT") is refused by a fixed rule, whatever the model picks.
* Every setting has a voice command, including the office hours' times and the trigger news, and the spoken confirmation says it can be changed in Settings.
* The daily sign-in question for triggers is asked only when Zerodha holdings are synced.
