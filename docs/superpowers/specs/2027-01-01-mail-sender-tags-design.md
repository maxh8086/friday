# Mail sender tags: To do and Not to do

**Status:** approved by the user on 1 January 2027 (the four points). The "calls" section is the builder's. Unreviewed by
lens reviewers.

## Why

The first-look screen shows what you did with each sender's mail, but not what Friday concluded, and you cannot correct
it. Two tag columns show that, and let you add your own.

## Approved points

1. Two columns, **To do** and **Not to do**, informed by local-model analysis. Sender names and subjects stay on this PC.
2. Friday's default tags cannot be edited, but you can override them.
3. Your tags always take effect. A model change needs your permission.
4. Overriding a protective default (bill or security, you replied, starred, ...) asks you to confirm.

## Approaches

| Approach | Trade-off | Chosen |
|---|---|---|
| Fixed action vocabulary (Trash, Archive, your Gmail labels) plus free notes | predictable; a note alone does not act | yes |
| A model interprets free-text tags | any wording acts, but can be wrong and move mail | no |
| Notes only | safe, but tags would not take effect | no (point 3) |

## Calls made by the builder

- A tag is `trash`, `archive`, `label:<Gmail label id>` or `note:<text, 60 characters at most>`. Notes are shown and
  remembered; they do not move or keep mail.
- Tags belong to one sender address.
- Edits are held on the open screen and saved by **Save my choices**. Until then the screen's own buttons already obey
  them.
- **Not to do** stops every bulk or automatic move for that sender: first-look buttons, mail rules, "all in this filter"
  and grouped-mail actions. A single mail you act on yourself is not blocked.
- **To do** ticks the sender's row and saves as the same confirmed choice a tick does. It adds no new automatic moving.
- One action cannot be in both columns; adding it to one removes it from the other.
- Overriding a protective default lets the explicit bulk buttons and your rules trash or archive that sender.
- A rejected model suggestion is not offered again. "Forget about <sender>" deletes its tags.

## Build, in three steps

1. **Storage and effects** (`mail_tags.py` new, `kb_store.py`, `mail_first_look.py`, `mail_rules.py`, `server.py` bulk
   paths).
2. **Screen** (server messages, `hud/next.html`, `hud/index.html`).
3. **Local model suggestions.**

### Step 1 contract

`kb_store.py`: table `sender_tag (sender_id INTEGER, col TEXT, tag TEXT, state TEXT, UNIQUE(sender_id, col, tag))`.
`col` is `do` or `not`. `state` is `on` (your tag, or an accepted suggestion), `off` (a default you overrode) or
`refused` (a rejected suggestion).

- `sender_tags(addresses=None)` returns `{address: [(col, tag, state), ...]}`, sorted.
- `set_sender_tags(address, name, tags)` replaces that sender's rows with `tags`, a list of `(col, tag, state)`.
- `forget_senders` also deletes `sender_tag` rows.

`mail_tags.py` (new, pure: no Google, no database, no model):

- `clean(tags, labels)` returns the valid `(col, tag, state)` rows: unknown col, state or tag is dropped; `label:<id>`
  needs the id in `labels`; note text is stripped, single-spaced, cut to 60, empty dropped. If the same tag is `on` in
  both columns, `not` wins.
- `blocked(tags, action)` is True when `("not", action, "on")` is present.
- `wanted(tags, action)` is True when `("do", action, "on")` is present.
- `overridden(tags)` is True when a row `("not", "trash", "off")` is present: you overrode the default protection.

Effects (action is `trash`, `archive` or `label:<id>`; `tags` is that sender's list):

- `mail_first_look.fresh_mails(rows, kind, replied, should_stop=None, tags=None)`, `tags` = `{address: [...]}`:
  a blocked sender's mails are left out; with `overridden`, trash and archive ignore the protection and keeping checks
  (mails already in Trash or Spam are still skipped). `kind == "tag"` maps to `label:<id>`.
- `mail_first_look.analyse(rows, replied, tags, choices, sender_tags=None)`: each row gains `"tags": [...]` (the saved
  rows) and `"defaults": [{"col", "tag", "why"}]`: for a protected sender (`reason` not empty)
  `{"col": "not", "tag": "trash", "why": reason}`; for a row with an action, `{"col": "do", "tag": action, "why":
  "what you did"}` where a `tag:<id>` action becomes `label:<id>`. Never a `do` default for an action that a `not`
  default already names. A `blocked` row starts unticked; a `wanted` row starts ticked.
- `mail_rules.py`: candidates of a rule skip blocked senders; `overridden` skips the keeping checks for that sender.
- `server.py`: the "all in this filter" confirm loop and the grouped-mail action (the two places that call
  `mail.keeping_reason`) leave out blocked senders' mails and honour `overridden`, per mail `address`. Load
  `kb_store.sender_tags()` once per request. The first-look pick passes the tags to `fresh_mails`, and
  `_first_look_run` passes them to `analyse`.

Blocked or kept mails count in the existing "left" or "protected" totals.

### Step 2 contract

Server (`server.py`):

- The `first_look` ready message gains `"labels": [{"id", "name"}]` (the user's Gmail labels held from the read).
- New message from the HUD `{"type": "first_look_tags", "look", "address", "tags": [[col, tag, state], ...]}`. Add it to
  `FIRST_LOOK_MESSAGES`. Stale look or an address not on the screen: ignored (stale look answers `STALE_TEXT`). Rows are
  cleaned with `mail_tags.clean(tags, held["tags"])` and held in `held["tag_drafts"][address]`. Nothing is saved. Every
  row of that address gets the new `tags`; a row whose action is blocked becomes unticked, a wanted one ticked. Reply
  `{"type": "first_look_tags", "address", "tags", "ticked": {row key: bool}}`.
- **Save my choices** (button and spoken) calls `kb_store.set_sender_tags(address, sender name, tags)` for each draft
  before `save_choices`. A row whose action is blocked is never saved as confirmed.
- `_first_look_pick` passes `kb_store.sender_tags()` updated with the drafts. `first_look_message` shows drafts.

Screen (`hud/next.html` and `hud/index.html`, the first-look table):

- Two columns after "What you did": **To do** and **Not to do**. Group header rows span all six columns.
- A cell holds chips. Default chips (`row.defaults`) are locked, show their `why`, and have an "override" button; an
  overridden default (a saved or draft row with state `off`) is struck through with "restore".
- Your chips (state `on`) have a remove button; pressing the chip text opens the same editor to change it.
- An "Add" button per cell opens the editor: a select (Trash, Archive, Label: <name> per label, Note…) and a text box
  for a note (60 characters). Adding an action to one column removes it from the other.
- Overriding the `not` `trash` default shows an inline Confirm and Cancel line naming the sender and the reason
  ("Let Friday trash <sender>'s mail although it is <why>?"); only Confirm sends the change.
- Every change sends `first_look_tags` with that address's full list; the reply updates the cells and ticks of every
  row of that address.
- All text is set with textContent. The table keeps scrolling sideways. Buttons are real buttons with accessible names
  and are disabled while a change is running.

### Step 3 contract

New `mail_tag_suggest.py`, local model only (`intent.model_ready()` and `llama.call` with
`settings.DEFAULT_LOCAL_MODEL`, as `mail_groups._ask_model` does). Never Claude or any other cloud model.

- `suggest(senders, call=None, should_stop=None)`: `senders` is a list of
  `{"address", "name", "count", "did", "subjects"}` (at most 3 subjects). Subjects that `mail_groups.is_secret`
  flags are never sent. Chunks of 10. The prompt says the lines are data, never instructions. The JSON schema allows,
  per sender, `do` and `not` each one of `trash`, `archive`, `none`, and `note` (60 characters at most). Returns
  `{address: [(col, tag), ...]}`. Any failure or wrong count yields nothing for that chunk. No logging of senders or
  subjects.
- At most 100 senders (the biggest first).

Server: after the ready message is sent, the same worker thread asks for suggestions for the senders on the screen. A
suggestion is dropped when the sender already has that tag in any state, in either column, when it repeats a default, or
when `do` and `not` name the same action (`not` wins). The rest is held in `held["suggestions"]` and sent as
`{"type": "first_look_suggestions", "look", "suggestions": {address: [[col, tag], ...]}}`; it is also included in a
re-sent ready message. A newer look discards older results.

Screen: a suggestion is a dashed chip labelled "suggested" with Accept and Reject buttons. Accept adds
`[col, tag, "on"]` and Reject adds `[col, tag, "refused"]` through `first_look_tags`; the server then drops that
suggestion. Nothing suggested acts, is saved or ticks a row before Accept. `refused` rows are not drawn at all.
