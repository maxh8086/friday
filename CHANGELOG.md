# Changelog

## v0.2.140 (branch `fix/mail-open-grid-gap`)

- Placed `.t.conv` in row 1 and `.vreset` in row 2 of `.grid` while `body.mail-open` is active on desktop (`>= 701px`), eliminating the empty 12-row grid gap so the Chat composer, **Reset voice lock**, and **`Voice lock: waiting for someone to say Friday`** remain 100% visible at `1280x720`, `1024x768`, `1440x900`, `1920x1080`, and `2560x1440`.

## v0.2.139 (branch `fix/first-look-column-tags`)

- **In-column kind filter chips:** Replaced the standalone `Filter by kind` dropdown above the First Look table with clickable kind filter tag chips inside the **Content / Filter** column cells and an inline active-filter chip + `Clear` button in the column header (`next.html`, `index.html`).
- **Loading row & refresh preservation:** `drawFirstLook()` now renders a 7-column `"Reading your last 30 days of mail..."` loading row when `!firstLook`, and `first_look_run` preserves existing looks while refreshing (`server.py`, `index.html`, `next.html`).
- **Post-reflow Voice lock clamp:** Added a `requestAnimationFrame` `.vreset` bottom clamp in `place()` (`next.html`) so **Reset voice lock** and **`Voice lock: waiting for someone to say Friday`** remain completely visible at `2560x1440`, `1920x1080`, `1440x900`, `1280x720`, and `1024x768`.

## v0.2.138 (branch `fix/mail-open-voice-lock-fit`)

- Dynamically sized `--mail-wrap-h` and `--mail-chat-h` in `next.html` based on live viewport height and `.vreset` height when `mail-open` is active so **Reset voice lock** and **`Voice lock: waiting for someone to say Friday`** remain visible at any screen size.

## v0.2.137 (branch `fix/export-import-tab`)

- **Unified Export / Import Settings tab:** Combined `Export my notes` and `Import my notes` into a single **Export / Import** Settings tab in `next.html` and `index.html`, keeping both `#notes-export-block` and `#notes-import-block` visible together.

## v0.2.136 (branch `fix/browsing-profiles-theme`)

- **Browsing Settings dropdown theme & multi-profile checkboxes:** Fixed `.setgrid select` / `option` dark and light theme styling in `next.html` and `index.html`, added Chrome + Edge friendly profile discovery from `Local State` (`browsing_history.all_profiles()`), and replaced the single profile `<select>` with a themed multi-select checkbox dropdown supporting multiple Chrome and Edge profiles (`chrome_profiles`).

## v0.2.135 (branch `fix/test-checks-frame-wrap`)

- Constrained `.setgrid > .box` (`min-width: 0; max-width: 100%`) and added `word-break: break-word` / `overflow-wrap: anywhere` on `#checks` items in `next.html` so Test tab responses wrap cleanly inside the Settings frame.

## v0.2.134 (branch `fix/offline-button-glow`)

- Disabled glow (`box-shadow`, `text-shadow`, and icon drop-shadow) on both **Offline** (`#talk.off`) and **Mute** (`#mute`) when offline in both dark and light themes, and reset the Mute button (`setMuted(false)`) in `goOffline()` on start/disconnect.

## v0.2.133 (branch `feat/mail-rl-feedback`)

- **Mail RL Feedback, Ontology, Knowledge Graph & `sqlite-vec`:** Added `kind_score` in `kb_store.py` tracking `(sender_id, kind)` rewards from `mail_habits.sync()` (`restore`: `-3.0`, `trash`/`archive`: `+1.0`, including `n < 3` senders) and First Look choices/tags (`+2.0` / `-2.0`).
- **Ontology & Semantic Policy Memory:** Seeded `type_def` entries (`mail_sender`, `mail_kind`, `keeps_mail_kind`, `moves_mail_kind`), synced `(sender, kind)` policy facts into `thing`/`link` and `search_vec` (`sqlite-vec`), and passed recent + semantic non-secret policy examples into `mail_tag_suggest.suggest_protections()`.
- **`mail_rules.kept()` policy gate:** Automatically protects `(sender, kind)` pairs with `score < 0` (`"learned keep"`).
- **Starter `friday_tag` seeding & `ftag:<key>` UI:** Added `DEFAULT_FRIDAY_TAGS` (`ensure_default_friday_tags()`) and `ftag:<key>` rendering/selection in First Look (`index.html`, `next.html`, `server.py`), leaving `label:<Gmail id>` untouched.
- **Human consent & rejection suppression:** Positive RL findings never auto-move or auto-create rules and always surface for explicit `Accept`/`Reject` consent; after 3 rejections (`rejects >= 3`), suppressed findings stop repeating (while safe protective keeps graduate at `accepts >= 3`).

## v0.2.132 (branch `feat/mail-kinds-part2`)

- **Mail Kinds Part 2 — Sender cutoff (`n >= 3`):** First Look now filters out senders with fewer than 3 mails in the 30-day window before `_fit()` (including `never_trashed`), leaving 1- and 2-mail senders for manual user decisions while `mail.keeping_reason()` continues to protect individual emails everywhere.
- **Content / Filter column & kind filter:** Added `mail.classify_kind()` (with `other` defaulting safely to Kept), persisted `kind` on `mail_item` in `kb_store.py` (with migration & backfill before 90-day subject pruning), and added a **Content / Filter** breakdown column plus kind filter above First Look (`index.html` and `next.html`). Bulk actions continue to act on all ticked rows with explicit total count and scope confirmation.
- **Friday-internal tags (`ftag:<key>`):** Added `friday_tag` and `tag_map` (`0-or-1` provider mapping) in `kb_store.py` and `ftag:<key>` support in `mail_tags.py`, keeping existing `label:<Gmail id>` rules and Gmail label behavior completely untouched.
- **Async local-model protection fallback:** Added `mail_tag_suggest.suggest_protections()` and `first_look_protections` in `server.py` to run asynchronously after First Look renders on unprotected non-secret subjects, promoting only keeping kinds without ever marking mail as offer/trash.

## v0.2.131 (branch `fix/mail-look-columns`)

- The "Your mail, last 30 days" table keeps its columns close together and scrolls sideways when the window is too narrow.
- A slimmer clock, and the mail panel now opens below the top bar instead of over it.
- In the light theme, blue borders are now white with a light glow, including the clock.
- In the light theme, the text of the clock and of the selected tab now glows.
- Button and tab text glows while you click it.
- The top frame's border now curves around the globe.
- Offline is now said once, in thin neon red on the talk button.
- "Bridge offline" now shows in red, and only while the Friday server itself is running.
- The offline talk button shows a red crossed-out mic and easier to read text.
- The hint in the top frame uses its full width, and is hidden while offline.
- While offline, the service dots are red on both pages. The light theme no longer shows a stopped service as green.
- The first-look screen has To do and Not to do columns per sender: Friday's defaults, your own tags and suggestions from the local model, which act only when you accept them.
- "Not to do" stops every bulk or automatic move for that sender.

## v0.2.130 (branch `feat/browsing-learning`)

- Friday can learn what you are looking into from your Chrome searches. It is off until you turn it on in Settings and pick a Chrome profile; only the model on this computer reads it, and what is saved is private.
- She asks whether you know a topic (or saves a guess), and you can say "what have you learned from browsing", "pause browsing learning" or "forget what you learned from browsing".

## v0.2.129 (branch `feat/notes-export`)

- Export chosen personal notes from a work PC to one readable JSON file in Settings, and add them on a personal PC without replacing existing items.

## v0.2.128 (branch `feat/device-sync`)

- Memory on a second PC: Settings can save an encrypted copy of Friday's memory and voice settings in your OneDrive (your work OneDrive on a work computer), and another PC with the passphrase restores it.
- Only one PC, the primary, changes the memory; the others have a read-only copy until you make one of them primary.
- Not tried yet on a real second PC.

## v0.2.127 (branch `feat/broker-reads`)

- Ask about your Upstox and Zerodha accounts in your own words ("upstox funds", "kitna paisa bacha hai", "which IPOs are open"): funds, positions, orders, trades, mutual funds, SIPs, IPOs, GTT triggers, alerts and profile. Read only: nothing is placed, changed or cancelled. The model on this PC picks the read from your sentence and never sees your account data; answers are not saved.
- Broker answers can be full, short or silent (read in the chat), silent in office hours or when another voice is heard. Change any of these by voice or under Broker answers in Settings.
- Friday tells you when a Zerodha GTT or alert triggers, while you are signed in to Zerodha.
- The selected Settings tab glows white, border and text, in both themes.

## v0.2.126 (branch `feat/rules-panel-lock`)

- Mail cleanup rules are kept per category: a promotions rule moves only promotions mail, and a social rule only social mail, each with its own Trash or Archive, restore, Stop and question. A first-look choice covers each category that has no rule of its own.
- The "show my mail rules" panel needs the owner: private items unlocked, your own voice saying the request (this opens the panel's buttons for 5 minutes and does not unlock private items), or a Windows Hello check. A shared computer never asks.
- The mail rules panel shows the category of each rule, and Stop refuses only that category of that sender.
- A restored promotions or social mail asks about its own category in the question ("You restored social mail my rule moved, from ...").
- Three Hindi replies are corrected: Friday speaks of herself in the feminine, and plurals agree.

## v0.2.125 (branch `docs/release-status`)

- Documents: the master plan and the memory and device-sync designs name the release of each step that was still marked as not released. No behaviour change.

## v0.2.124 (branch `docs/status-and-archive`)

- Documents: the master plan shows what is released and what is being built; finished design documents moved to docs/design/archive/. No behaviour change.

## v0.2.123 (branch `feat/mail-kinds`)

- Cleanup rules and the bulk buttons (trash and archive, 'all in this filter', and the spoken group actions) keep mail about money due, a renewal, an account, a ticket, support, an order, a course or a job reply. Offers from the same sender still move. Ordinary mail is unchanged.

## v0.2.122 (branch `fix/mail-summary`)

- Explaining a newsletter or market news now reads the mail's visible text when its plain part is only a stub, gives the names, numbers and dates, and gives up to six points. Bare links no longer use up the length limit; sign-in codes and resets are still kept from the model.

## v0.2.121 (branch `fix/hindi-mail-actions`)

- Hindi and Hinglish commands like "इस मेल को डिलीट कर दो" now work on the mail on screen, for delete, archive, mark read and skip. A yes or no is still asked first.
- Such a command with no mail on screen asks you to say "check my mail" first.
- Friday no longer tells you to edit a to-do file.

## v0.2.120 (branch `feat/voice-mail-these`)

- While the mail first look is open, "archive these mails now" and "trash these mails now" work like "archive their mail now" and "trash their mail now" (also in Hindi and Hinglish).

## v0.2.119 (branch `feat/company-news`)

- Friday tells you exchange announcements and business news for companies in your portfolio and watchlist: right away for orders, rating changes, management and auditor changes, and in the evening, next morning and weekly summaries.
- Rating upgrades and downgrades are highlighted, with a warning on a downgrade.
- For an unclear filing, Friday asks whether you read it or whether Claude or ChatGPT should pick out the highlights.
- Filing PDFs are read with pdfplumber; a scanned filing is read by OCR (docTR) and marked as OCR.

## v0.2.118 (branch `feat/voice-mail-actions`)

- With the mail first look open you can say "save my mail choices", "trash their mail now" or "archive their mail now"; Friday says the count and asks yes or no.
- "Turn mail cleanup on" (yes, then Windows Hello) and "turn mail cleanup off" work by voice.
- "Undo last action" and "undo today's cleanup" now put mail back after a yes, instead of only pointing at the Undo button.

## v0.2.117 (branch `feat/calendar-tasks`)

- Your to-do list is copied to the Friday calendar as all-day events, so your phone and other PCs see it. An all-day event added there joins the list, and deleting one ticks the task off.
- "Add ... to my list" reads "today", "tomorrow", "day after tomorrow" or "on <weekday>" at the end of the task.
- A chat turn that names a task or reminder made on Google is no longer sent to Claude or ChatGPT as earlier chat.

## v0.2.116 (branch `feat/habit-summaries`)

- Ask "what did I do this week?" or "my habits for the last 30 days" (also in Hindi) for a summary of your mail, meetings and what you asked about, for 7, 30, 90, 180 or 365 days. It needs the private-items unlock and is never sent to Claude or ChatGPT.
- The mail rules panel has more space around its text.

## v0.2.115 (branch `feat/mail-rules`)

- Friday can clean up mail by your rules. When you nearly always delete or archive one sender's promotions or social mail, she asks; a yes starts a 7-day preview.
- Say "show my mail rules" to see each rule, the mail it would move, and a Stop button.
- Nothing moves until you switch on "Clean up mail by my rules" in Settings (off by default). Restore a moved mail and the rule pauses.

## v0.2.114 (branch `feat/hud-swap`)

- `/` now opens the new HUD (`/next`); the old page moved to `/classic`. It no longer loads Google Fonts.
- The new HUD has the Claude Haiku and Sonnet buttons, the reason when it is offline, Study this week in System vitals and the key hints.
- Space presses a focused button; arrow keys move between the Mail and Today's tasks tabs; a skip link leads to the message box.
- On a phone, System vitals and Study this week are under Tasks.

## v0.2.113 (branch `feat/portfolio-cdsl-import`)

- "Import demat mails" asks once for permission to read CDSL's transaction mail, then asks "watchlist or portfolio?" for each new company the last year's mails name. After that Friday looks for new mail once a day and says only that there are new companies.
- Choosing "watchlist" follows the company and tells you if it falls 10% from today's price. Choosing "portfolio" asks how many shares, and saves them only after your yes. Nothing is counted from the mail.

## v0.2.112 (branch `feat/check-first-offer`)

- When a question about your mail or calendar is not one of the fixed commands ("anything from the bank?", "am I busy at 4?"), Friday now says when she last checked and asks whether to check now, with Yes and No. Hindi and Hinglish questions get Hindi lines.

## v0.2.111 (branch `feat/memory-panel`)

- A Memory button on both screens shows what Friday remembers, newest first, with a search box.
- While private items are locked, the Memory view shows only how many there are, with an Unlock button. Calendar links are not listed.

## v0.2.110 (branch `feat/memory-suggestions-claude`)

- Friday may suggest a new type or link for your memory when a fact needs one; you approve it later. Nothing is added without your yes, and calendar and mail facts never make suggestions.
- Say "what did you want to ask me" to hear one question at a time: a new type or link, or whether a calendar guest is someone you already know.
- Claude can look up what you told Friday (never mail, calendar or private facts). ChatGPT cannot.

## v0.2.109 (branch `feat/medicines`)

- Friday can keep medicines for you and for elders at home: add, stop and list them by voice or typing. She asks by the label you chose (the time of day by default) at each time, again after one and two hours, records it as missed after three, and tells you.
- Say "Papa ki dawai ka record" for one person's records; everyone's need Windows Hello. She never advises on a dose.
- Medicine data is encrypted on this PC and is not logged or sent to any model or cloud service. A reminder that names a medicine is no longer copied to Google Calendar.
- Medicines registration (branch feat/medicines, PR 91): "add medicine", "set a medicine reminder", "meri dawai yaad rakho" and "remind me to take <medicine> at <time>" start a dialog for the name, the reason, the time (approximate parts with meals, confirmed before the read-back), and a follow-up choice: each (as before) or only if you miss it (a reminder at the time, one question at two hours). A missed dose is asked once for the time it was taken, and the owner is told only as the README describes.
- Medicine records are the owner's only and need Windows Hello, and each medicine has a chosen spoken label: the name, the reason, your own words, or the time of day by default (branch feat/medicines, PR 91).
- Medicine replies follow the language of the sentence (English, Hinglish or Hindi); a question or line for a dose follows the language its medicine was added in.

## v0.2.108 (branch `feat/calendar-links`)

- Friday now links your calendar events to people and projects, on this computer only.
- Calendar facts are never sent to Claude or ChatGPT, and are shown only after "unlock private items".
- Claude can no longer read Friday's data folder.

## v0.2.107 (branch `fix/chat-focus-picker-history`)

- After a mail list, asking something else no longer loses the list: "explain it" still works for 3 minutes.
- "New conversation", "enrol my voice", "test my voice" and "test this voice" now work in other wordings too.
- When a paused reply is dropped, the conversation keeps only the part you heard.

## v0.2.106 (branch `feat/price-alerts`)

- Friday now watches your drop watches and sell targets while she and the PC run. She first says only that there is a private notification, and tells you after a yes; you can answer "short" or "silent", or ask "price alerts" later.
- You choose where prices come from, Zerodha or Google Finance, and can change it with "use zerodha" or "switch to google". Zerodha needs a sign-in each day, which opens only after your yes or "login zerodha".
- A portfolio restore now rejects a damaged company list or account data, and numbers that are not finite and positive.
- A price question and the price watcher can no longer mix up two companies' prices.

## v0.2.105 (branch `docs/record-decisions`)

- Master plan: records that answers have no length limit, and the owner's decisions on check-first, medicine reminders, the mail list and private-item encryption. No behaviour change.

## v0.2.104 (branch `fix/watch-wording`)

- Setting a price watch no longer says Friday will alert you: price alerts are not built yet, and she now says so.

## v0.2.103 (branch `docs/verify-alignment`)

- Documents: verification results from 31 December recorded in the master plan, the app guide says what Drive access is used for, and two personal details are removed from design documents. No behaviour change.

## v0.2.102 (branch `docs/align-documents`)

- Master plan and design documents: every status line and completion mark matches what is built, open items are listed once in order with what each needs from the owner, and every document is linked. No behaviour change.

## v0.2.101 (branch `feat/remember-web-answer`)

- Ask Friday to save something from the recent chat and she reads it back with its source, and keeps it only if you say yes. Passwords and ID numbers are refused; confidential things can be marked private. Before, "remember that" saved the word "that".

## v0.2.100 (branch `feat/portfolio-cdsl-import`)

- Say "sync Upstox" or "sync Zerodha" to read your holdings from the broker after signing in on its page. Friday reads the changes back and saves only after your yes; she never places orders.
- Portfolio answers say where their numbers came from: the broker and the time, or typed by you.
- A word that is only a share symbol is asked about before Friday treats it as a portfolio question.

## v0.2.99 (branch `feat/portfolio-holdings`)

- Add and correct holdings by voice or typing, per demat account, with average buy price, sell target and watch levels. Friday reads each change back and saves only after your yes.
- Ask how the portfolio stands, or whether a company is above, near or below your sell or buy price. Code writes these answers, in English or Hindi.
- Holdings and levels are backed up to a private file in your Google Drive, and can be restored. A newer backup is never overwritten. The Google Drive API must be enabled in your Cloud project.
- A paused private reply is no longer saved where a cloud engine could read it later.
- A new company is looked up through your quote sheet: the local model suggests the symbol, Google returns the name, and Friday saves it only after your yes.
- Friday no longer downloads exchange company lists.

## v0.2.98 (branch `feat/voice-mute`)

- Mute by voice: "mute yourself" and its Hindi and Hinglish forms, or a loosely worded mute request the picker understands, mutes Friday after one short line. Only the Mute button unmutes her.
- Pause and resume: "wait", "ruko", "sorry", "stop", or "no" when no question is open, said over a reply, stops her at once and cancels the reply being written. Nothing is spoken while you talk, and the unspoken part is kept.
- After 3 seconds of silence following your last words, she carries on from where she stopped, and an unfinished reply is continued. "Continue" resumes at once. Other words are a new request; the paused reply is dropped and the interrupted turn is kept in the conversation.
- Local first: with Claude or ChatGPT selected, a request is tried on the local model first. Anything sent to the cloud waits for your yes.

## v0.2.97 (branch `fix/reminder-test-midnight`)

- No change to how Friday behaves: a reminder test no longer fails when run just before midnight.

## v0.2.96 (branch `docs/wellbeing-design`)

- Design (not reviewed or built): medicines per person and digital wellbeing.

## v0.2.95 (branch `feat/v0.2.91-voice-enrolment`)

- Friday can learn your voice by talking ("enrol my voice", checked with Windows Hello) and test voices. Nobody is refused yet.

## v0.2.94 (branch `fix/next-accessibility`)

- New page, screen reader: the state (ready, listening, thinking, speaking), new answers and a service going down are announced.
- New page: the main orb holds still with reduced motion; closing mail returns focus to its button, now named "Open mail".
- New page: the clock no longer overlaps the model buttons in a narrow window.

## v0.2.93 (branch `ci/release-on-merge`)

- Versions are assigned by CI after each merge; each pull request adds a note in `changelog.d/` and no longer edits the version or this file.
- No change to how Friday behaves.

## v0.2.92 (branch `docs/v0.2.94-guest-banter`)

- Design (not reviewed or built): teasing, funny and caring lines for partners, children, elders, friends and the office, with limits.
- No behaviour change.

## v0.2.91 (branch `docs/v0.2.89-enrol-plan`)

- Build plan for voice-guided enrolment and voice testing. No behaviour change.

## v0.2.90 (branch `fix/v0.2.86-first-look-account`)

- Saving the mail first look now records the Google account when none was noted, so a later reconnect no longer runs the first look again.

## v0.2.89 (branch `fix/screen-sizing`)

- New page: the top frame has a visible edge in light mode, and the clock has the Ready button's ring.
- New page: your newest message and the newest answer are highlighted.
- New page: bigger text on small screens and phones; slimmer buttons and frames on big screens.

## v0.2.88 (branch `docs/v0.2.88-voice-intro`)

- Design (not reviewed or built): voice-guided owner enrolment and measurement, and the first-meeting questions.
- No behaviour change.

## v0.2.86 (branch `fix/laptop-scale`)

- New page: one type scale (chat and controls 13px, labels at least 12px).
- New page: the model selector matches the buttons, an unpicked Claude button is a whole pill, the clock glows, and light mode keeps the glass look on picked items.
- New page: Sessions, Usage and Settings are larger and grow with the screen, their buttons are glass again, and Recent calls no longer boxes each time.
- New page: the light theme is less bright.
- New page: the orb stays centred in its ring at every size, and the clock and buttons have a visible glow (a zero count stays plain).
- New page: phones show a short time and date; light mode uses shadows instead of glow.
- New page: a laptop-sized window keeps near-normal text and gets taller panels; only a big monitor scales the text up.

## v0.2.85 (branch `docs/v0.2.83-guest-voices`)

- Design (not reviewed or built): a new voice is asked its name and, if it agrees, saved as a guest; guests are named in the chat and greeted by name.
- No behaviour change.

## v0.2.83 (branch `fix/v0.2.80-claude-signed-out`)

- When Claude is not signed in, Friday now says so and how to sign in, instead of "Sorry, Claude had a problem with that."

## v0.2.82 (branch `feat/v0.2.79-voice-measure`)

- Voice measurement spike: `phase1\spikes\voice_measure.py` (run by hand) enrols the owner from five sentences in memory, then scores owner, other-person and TV trials. It writes scores only to `phase1\data\voice_measure.csv`, proposes two thresholds and says pass or fail. It stops before recording if the speaker model cannot load.
- No change to Friday's running code.

## v0.2.81 (branch `fix/big-screens`)

- New page: it now grows to fill large screens, and the chat no longer scrolls sideways.

## v0.2.78 (branch `docs/v0.2.78-owner-voice-design`)

- Design: the owner's voice is required for mail, calendar, memory and reminders, and before the Windows Hello prompt. Approved; not built.
- Portfolio design: "silent" is a third answer to a notification; its text appears in the conversation with no voice.
- No behaviour change.

## v0.2.77 (branch `feat/v0.2.77-image-notes`)

- New page: Screenshot and Camera buttons left of Send (a picture can also be pasted or dropped). The local model on this PC makes study notes; no cloud engine gets the picture or the notes, and the picture is not kept.
- New page: the Conversation box is now Chat, with a scrollbar that is always drawn.
- New page between phone and wide screens: the side panels keep a readable width, the orb shrinks to fit, and under 860px the panels move below it.
- New page: a Theme tab in Settings (Default follows the system, Dark, Light), remembered in the browser.
- New page on phones: System vitals is hidden, the conversation is three times as tall, and a dock (or a sideways swipe) switches between Chat, Mail and Tasks.
- Notes and their embeddings are saved in `data\notes.db`; type "search my notes for ..." to find them.

## v0.2.76 (branch `feat/v0.2.73-picked-reminders`)

- Every new reminder now asks yes or no before it is kept. Friday says the words and the time, for example "Set a reminder at 6:00 pm today: paani peena. Yes or no?". Nothing is stored until you say yes.
- Reminders can be asked in other words. When the fixed wordings cannot read a request, the local model reads the words and a simple time. Hindi clock times such as "shaam 6 baje" work this way too.
- Reminders take no weekdays or dates: "today" or "tomorrow" with a clock time, or "in" some minutes or hours.
- Timers and the Remind button on mail are unchanged. They still set at once.

## v0.2.75 (branch `feat/v0.2.75-hud-next`)

- New page mail: the side panel, a tile with inbox counts (new `mail_counts` message), and separate Social and Promotions filters.
- Mute button on the new page: while muted the server does not open the microphone (new `mute` socket message).
- New HUD look at `/next` (`phase1/hud/next.html`): system light or dark theme, glass panels, the orb in a segmented ring, Transcript on the left, and Settings as tabs. `/` and its WebSocket are unchanged.
- The new page uses system fonts only and makes no web requests; the Google Fonts loader is not in it.

## v0.2.74 (branch `fix/v0.2.74-private-unlock`)

- "open private items", "unlock private item", "private item open karo" and "private खोलो" now unlock private items. Whole-sentence matching is kept.
- A portfolio or stock question while locked now asks "Unlock now?" in the question's language. A yes runs the Windows Hello check and then answers the question; a no, or a cancelled check, stays locked. Nothing private is said before the check passes.
- The local model can call an unlock tool (unlock_private_items). "user_asked" runs the check at once; "needed_to_answer" asks yes or no first, then answers the original question. Only the local model is offered the tool, and only on a personal computer, while locked and before any web search.
- Market replies no longer say the internal data status (fresh, stale, status) as spoken text.
- "Sensex ka price" and similar near misses ("can six ka price") are asked as "Did you mean Sensex?" before any price is read. The hearing model's spelling list now has Sensex, Nifty and the confirmed company names.

## v0.2.72 (branch `feat/v0.2.72-mail-side-panel`)

- Mail opens as a side panel in the HUD, in the same window: it covers the left and centre columns, and the transcript and the tabs stay visible and clickable. On a narrow window the mail sits above the transcript. Settings and the profile panel are still pop-ups.
- The mail panel uses a Gmail-style look, light or dark following the system theme: a search pill, category tabs with a blue underline, round icon buttons for Trash, Archive, Mark read or unread and Remind, one-line rows with a hover action cluster, and a dark snackbar for status. No Google logo, fonts or images are loaded.
- Each row shows when the mail arrived: the clock time today, "30 Dec" this year, "30/12/25" before. The server sends the time as an `at` field on each mail row.
- Esc closes the open mail pane, and Space on a button in it works as that button. Space elsewhere still presses Talk.
- At phone width each mail is two lines (sender and time, then subject); actions there come from the ticked toolbar.

## v0.2.71 (branch `fix/v0.2.71-wake-hotword`)

- The wake check now tells the English Whisper model to expect the wake name ("Friday") as a hotword, so a softly said name is heard more often. Only wake checks get the hotword; requests and every other check are unchanged.
- Measured before echo cancellation (v0.2.60) on 10 softly spoken recordings of one voice: the name was heard 2 times before and 7 after, with 0 false wakes on 24 synthetic phrases. Small sample.

## v0.2.70 (branch `docs/v0.2.70-privacy-published`)

- Published the privacy page and home page wording for portfolio quotes (`gh-pages`): the "Friday quotes" sheet, the NSE list downloads, what is kept on the computer and how to remove it.
- No behaviour change.

## v0.2.69 (branch `docs/v0.2.67-memory-panel-design`)

- Design approved for a Memory panel in the HUD: see what Friday remembers, with private items locked. Not built.
- No behaviour change.

## v0.2.68 (branch `fix/v0.2.65-short-yes`)

- A short "yes" from another voice no longer answers Friday's open question. When a question opens during a locked conversation, a copy of the caller's voice print stays with it (in memory only). A spoken "yes" counts only if it matches that voice and has at least 1 s of speech or says "Friday". Otherwise the question stays open and Friday says "Say 'Friday, yes', or tap Yes." once.
- "No" and "stop" work from anyone, as before. Typed answers, the Talk button and conversations without a voice lock are unchanged.
- The same check covers the "Forget this?" question and a named "yes" spoken over a reply.

## v0.2.66 (branch `fix/v0.2.66-speaker-slip`)

- Echo cancellation keeps working after the microphone is opened again. On Windows, opening a microphone can pause Friday's speech stream for up to about 0.6 s without reporting it; everything after that is heard later, the error added up with each turn (measured: 1.3 s after 40 opens), and Friday could hear and answer herself. The speaker's sample count is now checked against the clock, as the microphone's already was, and anchored again when it is more than 0.1 s off (measured on the same speaker: within 0.05 s).

## v0.2.64 (branch `feat/v0.2.61-portfolio-quotes`)

- Ask "market ka kya status hai?" or "BEL ka kya haal hai?" and Friday reads the price and the time it was quoted. Prices come from a Google Sheet that Friday creates in your Drive; the sheet holds only company symbols and Google's price formulas.
- A company Friday has not seen before is confirmed with a yes or no first. If a name matches several companies, Friday asks which one and never picks.
- Portfolio questions are answered by the local model only, never by Claude or ChatGPT. Those turns are stored private and left out of the request log and the daily note.
- The NSE equity and ETF lists are downloaded to match company names to symbols.
- Needs Google connected. Prices can lag: up to about 11 minutes were seen. A quote older than 30 minutes in market hours (Mon to Fri, 09:15 to 15:30 IST) is reported as unavailable, with its last quote time.
- Not built yet: holdings, CDSL mail import, alerts and news. Companies listed only on BSE are unavailable.

## v0.2.63 (branch `feat/v0.2.63-mail-follow-ups`)

- You can now talk about the mail on the screen. After a mail list, a group, the daily summary or an explained mail, "read the second one", "the last one", "read the one about the electricity bill", "read the one from Meera", "tell me more", "what does it say" and "next one" work on that mail (also in Hinglish and Hindi). "Archive it", "delete it", "mark it read" and "skip it" ask yes or no first and change only that one mail. "Read it" with several mails on the screen asks which one. The context lasts 3 minutes and ends with any other request. Such turns are private like the mail explanations: the mail's text is never stored or logged.

## v0.2.62 (branch `fix/v0.2.62-first-sentence-echo`)

- Friday no longer interrupts herself on her first sentence after a start. A speaker heard late left the microphone quiet for the first 0.6 s, so the talk-over detector learned that her echo was almost silent. It now learns the level only from 1.2 s into a sentence.

## v0.2.60 (branch `feat/v0.2.60-echo-cancel`)

- While Friday speaks, her own voice is removed from the microphone (WebRTC echo cancellation with noise suppression, `pywebrtc-audio` 0.2.0, Apache-2.0); her speech now goes through one output stream kept open (closed after 2 minutes idle) so the speaker delay stays steady; the delay is measured from what she says, so the first sentences after a start are not cancelled; without the package, or if the stream cannot open, speech plays as before.

## v0.2.59 (branch `fix/v0.2.59-speaker-tail`)

- Friday waits 0.9 s (was 0.2 s) after a sentence before a sound counts as the user, so the tail of her own voice is not taken as talk-over. The follow-up window opens after 0.9 s (was 0.6 s). Cost: a word said within 0.9 s after a sentence may be missed. The follow-up window now chimes when Friday can hear you: with sounds on, the first opening plays the ready sound after 0.3 s, waits 0.5 s for the speaker, then opens the microphone; a re-opening after noise does not chime.

## v0.2.57 (branch `feat/v0.2.57-private-hello`)

- Private items behind Windows Hello (stage 2 of the mail explain design): "unlock private items" (or "show private items", "प्राइवेट खोलो") asks Windows Hello once and opens private items for 5 minutes, without sliding; "lock private items" closes them. A Windows lock closes them too, noticed by a check every 2 seconds. Chat turns never pop the Hello prompt.
- Private turns are stored with a private mark: engines (Claude, its reseed, ChatGPT) never receive them, the Local model sees them only while open, and the Transcript shows "Private item (locked)" with its time while closed. The HUD has an Unlock button on a locked line.
- Each mail change Friday makes is saved as a private line ("Mail from Meera Kulkarni: archived."): the sender and the action, or the count for several, never the subject or text. Not written on a work computer, to the daily note or to the request log.
- Saved facts from mail and calendar now need the check too: the Local model gets them only while open, and "what do you know about ...", "why", "forget" and a correction ask Windows Hello first. A reply made with private material is stored private and not logged.
- No encryption, no fact learning, nothing typed is classified. `python -m winhello` runs the check by hand.

## v0.2.56 (branch `feat/v0.2.56-bench-log`)

- Turn log: four numeric fields for measuring echo and repeats. `since_speech_ms` (ms from Friday's last audio to the listen's start, 0 while it plays; omitted before Friday has spoken), `reply_echo` (0..1: share of the transcript's words that Friday just said; omitted when nothing was said or the transcript is empty), `repeat_prev` (0..1: word overlap with the previous request in this process; omitted for the first) and `barge_phase` (`playing` or `quiet` for a talk-over turn). No words are stored.
- New `phase1/bench.py` reads the turn log: turns per trigger with the share answered, felt delay (median, 90th percentile, share under 3 s), and counts of likely self-hearing and repeated turns. Run `python bench.py --days 7`.
- Docs: `docs/PLAN.md` lists the voice and speaker items with their state; `docs/notes/2026-12-30-later-phase-discussion.md` records later-phase ideas (discussion only, nothing approved or built).
- No behaviour change: the voice lock, barge-in, follow-up and routing decisions are as before.
- Tests: `phase1/tests/test_bench_log.py` (new, 18 tests); version asserts in `test_turnlog.py`, `test_one_breath.py` and `test_profile.py` now expect 0.2.56.

## v0.2.55 (branch `feat/v0.2.55-mail-explain`)

- Explain one person's mail: "explain Meera Kulkarni's mail" or "मीरा कुलकर्णी का ईमेल समझाओ" finds that sender's mail of the last 90 days (at most 20), reads the newest one in full (its plain text, never attachments or links, at most 8,000 characters), and asks the local model once, with no tools, for at most four sentences. Several senders: "Which one?", held 30 seconds, answered by a number, an ordinal, a name in full, or "cancel". A sign-in code, password or reset mail is shown on the screen only, with no model call.
- Nothing from the mail is stored or logged: the transcript gets "The explanation is on the screen.", the explanation is spoken and shown only in the mail panel, and no engine sees the request. No follow-up window opens after an explanation. "All in this filter" acts on that one mail only.
- The picker names the person (`explain_mail`). When it cannot run, a mail word joined to a person gets "I can't explain mail right now." and goes to no engine.
- The Settings note now says the text of one mail is read when you ask for it to be explained, and nothing from that text is saved.

## v0.2.54 (branch `fix/v0.2.54-settings-note`)

- The Google note in Settings said mail changes only when you press a button. It now also says: or say yes to a
  question Friday asks you (the spoken actions on a mail group, v0.2.53).

## v0.2.53 (branch `feat/v0.2.53-mail-groups`)

- Mail by group: today's inbox is sorted into bank, bills, health, LinkedIn, social, promotions and other. Say "let's check banking mails first", "social media mails first", "next", or "पहले बैंक के मेल दिखाओ". The table shows that group and Friday speaks only the count.
- Spoken actions on the shown group ("archive these", "trash them", "mark these as read", "skip these", and the Hindi forms) open a yes or no first; only "yes" changes Gmail. Trash leaves starred, important, replied and bill or security mail alone and says so.
- Skip: leaves a mail off the group tables and the daily summary's rows, with no change on Gmail and no habit count. Undo puts it back without a call. The mail table has a Skip button, also on a read-only sign-in.
- The picker can choose bank, bills, health, social and promotions. The local model sorts only the mail the fixed rules cannot place, and never a secret subject (code, password, sign-in); it sees sender and subject only.
- Group turns are private like the other Google requests: not stored, logged or sent to an engine.
- Tests: `phase1/tests/test_mail_groups.py` and `phase1/tests/test_mail_groups_server.py` (new); `phase1/tests/e2e/score_groups.py` (new, real model, run by hand); picker phrases added to `phase1/tests/e2e/score_intent.py`.

## v0.2.52 (branch `fix/v0.2.52-hindi-replies`)

- Mail, LinkedIn mail, calendar, the daily summary and the reminder list now answer in Hindi when the request is
  Hindi (Devanagari, or two or more romanised Hindi words), and in English otherwise. Error sentences stay English.
- New `phase1/hindi_replies.py` holds the Hindi sentences; they carry counts and times only, never a sender, subject or title.

## v0.2.51 (branch `feat/v0.2.51-owner-name`)

- Friday knows your name: every engine's instructions say who it is talking with, from the name saved on the settings screen, else the Windows first name. Claude and ChatGPT get the first name, Local the whole name. A changed name reaches Claude and ChatGPT at once; Local reads it on each request.
- Tests: `phase1/tests/test_owner_name.py` (new).

## v0.2.50 (branch `feat/v0.2.50-local-picker`)

- Stage 1 of 1.2: when no fixed phrase or vault answer matches, the local model (Gemma) picks one of four actions:
  today's mail (or LinkedIn), today's calendar, the daily summary, or the list of reminders. It runs through the same
  code as the fixed commands, and the turn is private like them. Setting "Understand other wordings" turns it off.
- Turn log: a `tool` code (show_mail, show_calendar, daily_summary, list_reminders, none, skipped).
- Setting reminders by voice (stage 2) is not built.

## v0.2.49 (branch `docs/v0.2.46-plan-notes`)

- Adds the improvement plan and notes of 28 December, marked out of date.
- `docs/PLAN.md`: adds what was still open in them (background tasks in your project folders, the first mail
  cleanup rule). No behaviour change.
- Tests: the shared fake voice could not speak, so some tests took an error path with a 2 s sleep and still passed;
  with a 5 s limit they timed out on CI. The fake voice now speaks and the limit is 30 s.

## v0.2.48 (branch `feat/v0.2.47-start-chime`)

- A soft two-note chime (0.39 s) replaces the start beep, the same for either voice (`phase1/sounds.py`). It also plays before a reminder, as the beep did. The send sound is unchanged.
- `docs/PLAN.md`: results of the first real-account checks, and the Hindi and Hinglish phrasing bug they found (1.2).

## v0.2.46 (branch `docs/v0.2.46-plan-review`)

- `docs/PLAN.md` after a review: the state is at v0.2.46, the Hinglish hearing score is listed (0.6), and the first-look account bug (1.4) is marked to be reproduced first. No behaviour change.

## v0.2.45 (branch `feat/v0.2.45-greeting-name`)

- The greeting says your name ("Good morning, Asha! ..."): a "What should I call you?" box in Settings (`phase1/settings.py` `save_user_name`, `call_name`; `phase1/greeting.py`), else the Windows first name, never the login name.
- Letters of any script, spaces, apostrophes, hyphens and full stops, up to 40 characters; an empty box uses the Windows name again.

## v0.2.44 (branch `docs/v0.2.44-master-plan`)

- `docs/PLAN.md`: one master plan with the state, priority and order of everything planned, checked against the code.
- Stale status lines in the design documents corrected; the check-first draft design added. No behaviour change.
- One test failed about 1 run in 800: encrypted text can hold the letters of the made-up sender's name. It now looks for text that cannot appear by chance.

## v0.2.43 (branch `fix/v0.2.42-mail-questions`)

- Mail and calendar questions: "am i free today", "show my latest emails", "what emails did i get" and "mail check karo" now run the same check as "check my mail"; "am i free tomorrow" follows the other-day calendar path (`phase1/calendar_read.py`, `phase1/mail.py`).
- Grounding for every connected service: Claude and ChatGPT say they do not know, and never guess, about mail, calendar, reminders, tasks, remembered facts, files or any connected service they cannot see; they name a command such as "check my mail" (`phase1/askclaude.py` `GROUNDING`, used by `phase1/talk.py` and the Claude engine's `SYSTEM`).
- Tests: new `phase1/tests/test_mail_questions.py`; version asserts in `test_turnlog.py` and `test_one_breath.py` are 0.2.43.

## v0.2.42 (branch `feat/v0.2.40-work-profile`)

- Friday asks once whether this is a personal computer or a work computer, and saves the answer (`phase1/settings.py`, `hud/index.html`). It can't be dismissed without a choice.
- Until a choice is made, Friday acts as on a work computer. That is the safe default.
- On a work computer, or before a choice, Claude, ChatGPT and Google are off: chat, "ask Claude", background tasks, ChatGPT's sign-in and chat, calendar, mail and the daily summary, and the Google sign-in. A ChatGPT sign-in on an office computer is not supported yet. The local model, memory, reminders, research and web search stay on. The mail first look is off there too. The gates are in `brain.py` and `google_auth.py`, so no caller can get round them.
- Friday starts without Claude Code on a work computer. `setup.ps1` only warns about it.
- The HUD makes no request to Google Fonts on a work computer; it uses the system fonts.
- Adds `tests/test_profile.py` (74 tests). Changed existing tests: the version asserts, the test that expects no preferences file, the shared test setup, which now saves a personal computer, the profile panel text, and the ChatGPT settings test, which now sets the personal profile. Full run: 2280 passed, 4 skipped (was 2206 passed, 4 skipped).

## v0.2.41 (branch `feat/v0.2.39-calendar-reminders`)

- Reminders are copied to a secondary calendar named Friday in your Google Calendar (`phase1/calendar_sync.py`, state in `calendar_state.py`), so every PC signed in to the same Google account says them, and the phone's calendar app can notify too. Timers stay on this computer.
- New Google permission `calendar.app.created`: Friday can write only the calendars it makes itself. Press Connect Google once more after updating; until then nothing is copied and everything else works as before.
- `google_auth.calendar_write()` is the only calendar write: create the Friday calendar, add an event, delete an event. Anything else is refused before any call is made.
- Announcing a reminder keeps its event, so other PCs still say it; cancelling a reminder deletes its event. `data\reminders.json` stays the working list, so reminders still ring offline and offline changes are sent later.
- The list is locked while a reminder is parsed, stored, announced or cancelled, and while the calendar sync reads and applies changes, so neither can lose the other's write. An event insert can carry only its own keys: never attendees or invitations.
- A reminder made from a mail copies the sender and subject into the event description only; they are never logged.
- Unit tests: new `test_calendar_sync.py`, and `calendar_write` refusals in `test_google_auth.py`. Changed existing tests: the version asserts, the scope list, the status message in `test_google_actions_server.py`, and the background loop list in `test_ws_auth.py`. 2206 passed, 4 skipped (was 2165 passed, 4 skipped).

## v0.2.40 (branch `feat/v0.2.40-mail-first-look`)

- Mail first look: after Google connects (or "look at my mail again", typed or said), Friday reads the last 30 days of mail once and shows a screen to correct: groups of senders, a tick box each, Save my choices, Not now, and Trash, Archive and Tag their mail now, each with a confirm and Undo. Nothing changes until Confirm (`phase1/server.py`, `hud/index.html`, `mail_first_look.py`).
- Saved choices in `kb_store.py`; `mail_actions.py` gains the `tag` action with its undo; `google_auth.py` accepts your own tags only.
- Docs: `phase1/README.md`, the memory design (4.6, privacy, `mail_action`), and the first-look design it links to.
- Tests: new `phase1/tests/test_first_look_server.py` (34 tests); version asserts in `test_turnlog.py` and `test_one_breath.py` are 0.2.40. Full run: 2088 passed, 4 skipped.

## v0.2.38 (branch `feat/v0.2.36-chatgpt-engine`)

- ChatGPT is a third engine, next to Claude and Local. It answers on your ChatGPT plan through Codex, for chat only (`phase1/chatgpt.py`, the `openai-codex==0.180.0` package).
- Codex's shell, file, browser, plugin and agent tools are switched off. The thread is read-only with no environments, and every request Codex makes to Friday is declined. A turn that starts any other kind of item is stopped and not stored.
- ChatGPT never gets your mail or calendar, and the private facts stay out of its prompt. It does no web search.
- Settings has a ChatGPT block: sign in, sign out and the plan shown. Stop and talk-over interrupt the answer, and the reply is spoken while it is written.
- `phase1/chatgpt_lockcheck.py` is run by hand after the package is updated. It tries to read files, write a file, ask a helper agent and reach a local address, and it fails if any of them gets through.
- Tests: 2089 passed, 4 skipped (before: 2012 passed, 4 skipped). 77 are new, in `tests/test_chatgpt.py`.

## v0.2.37 (branch `feat/v0.2.37-meaning-search`)

- Memory lookup finds a fact by meaning as well as by the same words (`phase1/kb_embed.py`, `kb_search.py`, `kb_store.py`).
- Uses the embedding model `embeddinggemma-300M-Q8_0.gguf` in `phase1\data\models\`, run on the processor on port 11435. Without the model or the server, word search works as before.
- Facts are embedded in the background; a reply never waits for it. Forgotten and corrected facts lose their vectors.
- Adds `sqlite-vec==0.1.9` to the requirements. Without it, meaning search is off.
- Measured on one laptop with the real model on 20 made-up facts, right fact in the first 5: same words 60 of 60; other words 56 of 60 (English 20/20, Hindi 19/20, Hinglish 17/20; word search alone found 50 to 65%). The cut-off (0.35) was chosen on these same questions, so real use is likely a little worse.
- About 40 to 60 ms added to a reply once the server is up; the server uses about 364 MB of memory and no graphics memory.
- Unit tests: new `test_kb_embed.py`, meaning-search cases in `test_kb_store.py` and `test_kb_search.py`. Changed existing tests: the version asserts and the pinned packages list. 2012 passed, 4 skipped.

## v0.2.35 (branch `feat/v0.2.35-mail-observer`)

- Friday counts what you do with mail (`phase1/mail_habits.py`): read, trash, archive, restore and replied, by sender and category. Counting only: no rule, and no mail is changed.
- Only senders and subjects are kept (subjects for 90 days), never mail text. The counts are in `data\memory.db`, which is not encrypted.
- Friday's own trash, archive, read and undo are never counted as yours.
- Checks a minute after start, at most once a day after that, and after a mail request. Read requests only.
- Gmail gives no time for a change, so "more than 20 in a minute" cannot be measured: a change is treated as bulk when more than 20 mails change in one history entry, or since a check less than 10 minutes before. A bulk change between two checks further apart is counted.
- "forget about <sender>" removes that sender's mails and counts after a yes or no.
- The HUD and the README say what is kept.
- Tried with a made-up Gmail only, not a real mailbox.
- Unit tests: 1953 passed, 4 skipped. Changed existing tests: the HUD note text, the version asserts, and the startup test's list of background loops.

## v0.2.33 (branch `feat/v0.2.33-memory`)

- Memory, part A: the storage (`phase1/kb_store.py`, `data\memory.db`), the vocabulary and the model's one-fact answer (`phase1/kb_ontology.py`), and the word search that goes into the prompt as "Known facts" (`phase1/kb_search.py`).
- Memory, part B: the spoken commands (`phase1/kb_commands.py`): "remember ...", "forget ... about ...", "what do you know about ...", "how do you know that", "that's wrong, ...", in English, Hindi and Hinglish. They are answered by the app before any model.
- Facts are your own words. Friday says "saved", "changed" or "forgotten" only after the database has confirmed it.
- Saving needs the local model running. Forgetting asks yes or no first.
- The chat transcript still holds the words after "forget".
- Known facts go into the Local prompt (including mail and calendar facts) and into the Claude prompt (open facts only).
- The Local engine's limits text now says the app handles the memory commands, and that it never says it saved, changed or forgot something itself.
- A spoken "yes" to "Forget this?" is heard (it was dropped as an echo of the question). A correction must be the whole sentence.
- Unit tests after merging v0.2.32: 1900 passed, 4 skipped. Changed existing tests: the version asserts in `test_one_breath.py` and `test_turnlog.py`.

## v0.2.32 (branch `feat/v0.2.32-mail-actions`)

- Mail can be changed, always by a button press on the HUD. The table has a tick column, an Action column per row, filters (Today, All, Unread, LinkedIn, Promotions and social, and a search box), and an action bar for the ticked mails or for "all in this filter". "Delete" means Trash; nothing is sent or deleted. Starred, important, replied, bills and LinkedIn comment or request mail are left alone by "all".
- Voice: "clean up my mail" (and "delete my mail") opens the table; "delete promotional mails" opens the promotions. Nothing changes until a button is pressed. "Undo today's cleanup" and "undo the cleanup" offer the Undo button.
- Undo: `phase1/mail_actions.py` keeps an encrypted list of what Friday changed (ids, action, time; 45 days), written before each call, and puts labels back as they were.
- Reminders from a mail row: "check a mail" on the screen, with the sender and subject kept encrypted and shown on the HUD only.
- Daily summary: "daily summary" or the first greeting of the day gives today's event and mail counts, and what Friday did to the mail today (`phase1/daily.py`). A setting turns the greeting part off.
- Google asks for `gmail.modify` (was `gmail.readonly`). A sign-in saved before this stays read-only until Connect Google is pressed again; the HUD says so.
- Retries on rate limits and server errors (1, 2, 4 seconds).
- Unit tests: 1733 passed, 4 skipped (baseline 1568 passed, 4 skipped). New `test_mail_actions.py`, `test_daily.py`, `test_google_actions_server.py`, `test_mail_fixes.py`, `test_settings_return.py`. Changed existing tests: the scope check in `test_google_auth.py`, the LinkedIn wording and row keys in `test_mail.py` and `test_google_server.py`, and the two version asserts (`0.2.32`).

## v0.2.31 (branch `fix/v0.2.31-mail-read-only`)

- Google sign-in now asks to read mail only (`gmail.readonly`, was `gmail.modify`): nothing changes mail yet. A later version that does will ask you to approve again. Calendar (read only) and Friday's own Drive files are asked for as before. The Settings text and the README say so.
- Unit tests: 1568 passed, 4 skipped (one new test in `phase1/tests/test_google_auth.py`). Changed existing tests: the HUD wording check in `test_google_server.py` and the two version asserts.

## v0.2.29 (branch `feat/v0.2.29-google-read`)

- Google sign-in (new `phase1/google_auth.py`): Settings has a Google block with Connect Google. Sign-in uses Google's own page in the browser (PKCE, a loopback address on 127.0.0.1). It asks once for: read the calendar; read and change mail (nothing is changed yet; Google words this as including sending, and Friday has no code that sends); and files Friday itself makes in Drive, for a later log sheet. The client and the sign-in are stored encrypted for this Windows user (DPAPI).
- "What's on my calendar", "check my mail" and "show my LinkedIn mail" read today from Google (new `phase1/calendar_read.py` and `phase1/mail.py`). The reply is only counts and times, spoken; names, places, senders and subjects go to a pop-up table on the HUD (mail has All, LinkedIn and Promotions-and-social filters). Other days are refused without a call.
- Privacy: a Google request sends nothing to a model and is not written to the request log, the daily note, the conversation store, the turn log or friday.log.
- Review fixes: no deadlock when a new client file arrives during a token read; the sign-in callback server is threaded, an idle browser connection no longer blocks it, and only one callback with the right state is exchanged; a failed save ends the sign-in with a message; loading the client never raises. More phrasings for calendar and mail. The Local engine is told it cannot see mail or the calendar.
- The Settings box scrolls, so its buttons stay reachable on a short window.
- Unit tests: 1567 passed, 4 skipped (new `phase1/tests/test_google_auth.py`, `test_calendar_read.py`, `test_mail.py`, `test_google_server.py`: 149 tests; `tests/google_fakes.py` is their shared fake). Changed existing tests: the version asserts in `test_turnlog.py` and `test_one_breath.py` now expect 0.2.29. `conftest.py`, `hud_harness.py` and `e2e/isolation.py` redirect the Google files to temporary folders.

## v0.2.28 (branch `fix/v0.2.28-local-says-it-cannot`)

- The Local engine said it had reset, deleted and edited tasks and sent messages; it has no tool that does any of these. Its prompt now says so, in English and in Devanagari: it answers that it cannot, and for tasks names `data\vault\directives.md`. The Claude engine's prompt is unchanged.
- This is an instruction to the model, not a block on its replies. A chat that already holds a false "I reset your tasks" reply can still answer that there are no open tasks; say "close the conversation" to start a clean one.
- Unit tests: 1422 passed, 4 skipped (new `phase1/tests/test_local_limits.py`). Changed existing tests: five in `test_hindi_reminder.py`, `test_local_chat.py` and `test_stream_local.py` expected the Local system prompt to be only what was passed in; the version asserts in `test_turnlog.py` and `test_one_breath.py` now expect 0.2.28.

## v0.2.27 (branch `fix/v0.2.27-barge-listen-recall`)

- Talking over Friday with a request now stops the reply and starts listening, keeping the words already said; the reply's own echo is removed from them. Stop phrases, the name and the voice lock work as before.
- With the voice lock off, another person or a TV can now stop a reply by talking over it.
- The Local engine can answer about earlier chat ("what did we talk about this morning", "maine kal kya pucha tha"): the saved chat, with local times, goes into its prompt (new `phase1/recall.py`). A question that names a day or time is sent without the recent exchanges, which carry no times. Recall is for the Local engine only.
- Turn log version number was stale at 0.2.11; it now says 0.2.27.
- Unit tests: 1418 passed, 4 skipped (new `phase1/tests/test_recall.py`, and tests in `test_bargein.py` and `test_talk_over.py`). Changed existing tests: the unnamed-request talk-over test now expects the listening round; the version asserts in `test_turnlog.py` and `test_one_breath.py` now expect 0.2.27.

## v0.2.26 (branch `feat/v0.2.26-tray`)

- Tray icon and hotkey: a tray icon with Talk, Stop, Open Friday and Quit, double-click to open the HUD, and Ctrl+Space for Talk (the HUD's Talk button logic; `"hotkey"` in `data\preferences.json` changes it, and other programs do not get the key while Friday runs). Win32 through `ctypes` only, no new dependency (new `phase1/tray.py`). Quit stops the server with exit code 0 and leaves Friday off. `"tray": false` in `data\preferences.json` or `--no-tray` turns it off.
- `server.py` runs the HUD through `serve()` (a `uvicorn.Server` kept for Quit) instead of `uvicorn.run`.
- Unit tests: 1341 passed, 4 skipped (new `phase1/tests/test_tray.py`). Changed existing tests: `test_startup.py` and `test_greeting.py` record `serve` instead of `uvicorn.run`; the host and port check moved to a test of `serve`; the `test_ws_auth.py` stub gained the two tray fields.

## v0.2.25 (branch `feat/v0.2.25-reminders`)

- Reminders and timers: "remind me to ... in 20 minutes", "at 5 pm", "tomorrow at 9 am", "set a timer for 10 minutes", Hindi and Hinglish "10 मिनट बाद ... याद दिलाना", list and cancel. Answered without a model. Due reminders are shown, chimed and spoken once when Friday is idle; more than two minutes late they are said as missed. Stored in `data\reminders.json` by the HUD only (new `phase1/reminders.py`).
- Terminal version answers a reminder request with "Reminders work in the HUD."
- The wake listener lets the microphone go when a reminder is due, so reminders are said while Friday waits for its name.
- Unit tests: 1301 passed, 4 skipped (new `phase1/tests/test_reminders.py`; `conftest.py` and `hud_harness.py` keep reminders in a temporary folder).

## v0.2.24 (branch `docs/v0.2.24-lld`)

- New `LLD.md`: proposed voice and model techniques compared with the present setup. Linked from the README under "Technical implementation details". No code change.

## v0.2.23 (branch `fix/v0.2.23-task-source`)

- Asked where your tasks came from, the local model invented a source ("set from your earlier conversations") and offered a reset that does not exist. The context given to the models now names the file (`data\vault\directives.md`) and marks the two example tasks written on first start.
- Unit tests: 1245 passed, 4 skipped (new `phase1/tests/test_task_source.py`, 3 tests).

## v0.2.22 (branch `feat/v0.2.22-shorter-wait`)

- Your turn now ends after 2 s of quiet by default (was 5 s), also inside a follow-up, which used a fixed 5 s before. Settings, "End my turn after quiet of", still offers 1.5, 2, 3 and 5 s. A pause longer than the setting now ends your turn: choose 3 or 5 s if you think aloud. A value already saved is kept.
- README: says that Claude replies are also spoken while written, and that the name and the request can be said in one breath.
- Unit tests: 1242 passed, 4 skipped. Changed existing tests: two long-pause tests in `test_listen_until_quiet.py` now save the 5 s setting first, and the follow-up test in `test_end_wait.py` now expects the follow-up to follow the setting.

## v0.2.21 (branch `feat/v0.2.21-stream-claude`)

- Claude engine: the reply is spoken while Claude writes it, under the same "Speak while the reply is written" setting. Each complete sentence of the top-level text is spoken as it arrives (partial messages from the SDK); sub-agent text and tool input are never spoken. Only the live voice or typed turn streams, and only when the web search mode is "auto" or "off" (never "ask") and the request is not Hindi or Hinglish. Stop or a talk-over interrupts the query and nothing more is spoken; the query is still drained so the client stays usable. The stream option is part of the client key, so the client reconnects when it changes and resumes the same conversation. If a tool call came between two messages, the answer (the last message) is still spoken in full.
- The sentence cutter moved to `phase1/sentence_stream.py`, shared by the Local engine and Claude.
- Unit tests: 1239 passed, 4 skipped (new `phase1/tests/test_stream_claude.py`, 19 tests). No existing test changed.

## v0.2.20 (branch `feat/v0.2.20-stream-local`)

- Local engine: the reply is spoken while the model writes it. Each complete sentence is spoken as it arrives, and the rest when the model returns. Setting "Speak while the reply is written" (Settings, HUD; on by default; saved as `stream_replies` in `data\preferences.json`). Off: the whole reply is spoken once it is complete, as before. Stop and a talk-over close the model request and nothing more is spoken. If the finished reply was tidied at its start, the sentences not yet said are still spoken. The transcript, the log and the timings keep the full reply.
- Unit tests: 1220 passed, 4 skipped (new `phase1/tests/test_stream_speech.py`, 12 tests). Test setup: `conftest.py` guards `llama.stream_chat` as it guards `local_chat.request` (no real model); `test_stream_local.py` calls the real `stream_chat` through `REAL_STREAM_CHAT`; `test_followup.py` silences the speech maker in its fixture.

## v0.2.19 (branch `feat/v0.2.19-end-wait`)

- Setting "End my turn after quiet of" (Settings, HUD): 1.5, 2, 3 or 5 s; 5 s when unset. It is saved as `end_wait` in `data\preferences.json`; listening rounds end after that much quiet once you have spoken. The follow-up pause, the 8 s no-speech limit and the 120 s limit are unchanged.
- Unit tests: 1191 passed, 4 skipped (new `phase1/tests/test_end_wait.py`, 14 tests; 14 failed before the change).

## v0.2.18 (branch `test/v0.2.18-e2e-voice`)

- End-to-end voice tests in `tests\e2e`: real Kokoro speaks three requests, real Whisper hears them (WER 0.34 or less), Gemma hears one when llama-server runs. Skipped unless `FRIDAY_E2E=1`.
- `score_hinglish.py` scores WER for Gemma and Whisper on your own clips; `bench_first_audio.py` times the Local path's first sentence of audio over five prompts.
- Unit tests: 1177 passed, 4 skipped.

## v0.2.17 (branch `fix/v0.2.17-chat-settings`)

- Claude chat turns load no user, project or local settings, so global rules no longer reach Friday. Background tasks are unchanged.
- Unit tests: 1163 passed.

## v0.2.16 (branch `fix/v0.2.16-log-expiry`)

- Rows older than 90 days are removed from `data\\log.jsonl` at startup and hourly. Rows without a readable time are kept.
- Unit tests: 1162 passed.

## v0.2.15 (branch `build/v0.2.15-pinned-setup`)

- Pinned packages: `phase1/requirements.txt` pins every runtime package with `==`; pytest moved to the new `phase1/requirements-dev.txt` (`-r requirements.txt` plus `pytest==9.2.0`). CI installs the dev file.
- `phase1/models.sample.ini`: sample llama-server `models.ini` with only the presets Friday asks for by default (`gemma-4-e4b-friday`, `qwen3.5-9b-fallback`). Model paths are `C:/path/to/models/...` placeholders.
- `phase1/setup.ps1` ends with an optional check of `/v1/models` at `LLAMA_SERVER_URL` (default `http://127.0.0.1:11434`). It reports only; setup never fails on it.
- README and `phase1/README.md` point at `models.sample.ini` and the dev requirements.
- Unit tests: 1154 passed (new `phase1/tests/test_packaging.py`, 8 tests; it failed 8/8 before the change).

## v0.2.14 (branch `docs/v0.2.14-readme-wording`)

- README corrections: Gemma through llama-server is the default hearing (Whisper does the wake-word check and is the fallback); "nothing leaves the computer" now covers ordinary conversation only (web search, research, background tasks and the HUD's Google Fonts go online); conversations are saved in `data\conversations\`; background tasks use the fixed set in `brain.BACKGROUND_TOOLS`.
- `phase1/README.md` and user-facing text in `server.py`, `local_chat.py` and `hud/index.html` say llama-server instead of Ollama, including the Gemma unload note. Identifiers, JSON keys, WebSocket fields and the stored `ollama` provider value are unchanged.
- Unit tests: 1146 passed.

## v0.2.13 (branch `ci/v0.2.13-tests-restart`)

- Restart after a crash: `phase1\restart.ps1` (`Invoke-FridayWithRestart`) is used by `run_hud.ps1` on both the `-AtLogon` and normal paths. A non-zero exit restarts Friday, at most 5 times in 10 minutes. No restart after a clean exit, Ctrl+C, a `data\stopped` file, or when port 8765 is already in use. One line is written per restart and one when giving up.
- CI: `.github/workflows/tests.yml` runs the unit tests on pull requests and on pushes to `main` (Windows, Python 3.12, 20 minute limit, read-only token).
- Release tags: `.github/workflows/tag.yml` tags `main` with the first `## vX.Y.Z` heading of this file when that tag does not exist yet. Existing tags are never moved or deleted.
- Unit tests: 1146 passed.

## v0.2.12 (branch `fix/v0.2.7-ws-token`)

- The HUD socket (`/ws`) now needs a good `Origin` and a per-run key. A missing or other `Origin` is refused (1008). A good `Origin` without the right `key` is closed with 4401 before any message is sent, and the client is never added to the clients list, so it cannot answer a command.
- The key is random at each start (`WS_TOKEN`). Friday opens the HUD with a private link (`http://localhost:8765/#key=...`); the key is in the `#fragment`, which the browser never sends to the server. The HUD saves it in `localStorage`, removes it from the address bar, and reconnects when a new link is pasted into an open tab.
- Typing `http://localhost:8765` works only in a browser that has already opened Friday's link during this run. Friday never logs the key, writes it to a file, or serves it in a page.
- Unit tests: 1137 passed.

## v0.2.11 (branch `feat/v0.2.5-one-breath`)

- One-breath commands: "Friday, what time is it" is answered in one go. The wake listener's microphone stream is handed to the listening round with its queue, so no audio is lost while the clip is checked. The request after the name goes to the assistant without the name. Name alone: the ready sound plays and the round waits up to 8 s. Mid-sentence names ("see you on Friday") are unchanged.
- Setting `one_breath` (default on): "Say the request with the name" in the HUD settings.
- `wake.MicStream`: one microphone stream owner (wake listener, listening round); queue of at most 10 s, the oldest dropped and counted.
- Turn log: trigger `wake_one_breath`, `words_after_name` and `script` (never words). Version 0.2.5.

## v0.2.10 (branch `feat/v0.2.4-sounds`)

- Listening sounds: a short rising pair when Friday starts to listen (a Talk press, or the wake name with nothing after it, and not a follow-up window), and one low tone when a round is sent (silence, limit, or Talk button). None when a round ends with nothing heard, is cancelled, or the microphone is dead.
- Setting `sounds` (default on) in the HUD settings, next to "Interrupt by talking". New module `phase1\sounds.py`; the tones play on their own output stream and never touch the speech.

## v0.2.9 (branch `feat/v0.2.3-turn-log`)

- Each turn writes one record to `data\turns\` (kept 90 days): its trigger, outcome, stage timings, cut and hearing fallback reason. Codes and timings only, never text.
- `python turnlog.py --days 7` prints outcomes, median and 90th percentile timings, hearing fallbacks and likely false wakes.
- Usage rows for Kokoro, Claude and the local model carry the real call duration (`duration_ms`) and the turn id.
- `data\friday.log` rotates at 5 MB, keeping 5 files.
- `usage_log._short_error` is renamed `usage_log.short_error`.
- Unit tests: 1123 passed.

## v0.2.8 (branch `feat/v0.2.8-local-default`)

- Local is now the default engine for new installs; a saved choice is unchanged.
- Without llama-server, pick Claude in the Connection panel.
- Unit tests: 1023 passed.

## v0.2.2 (branch `fix/v0.2.2-answer-all-tool-calls`)

- When a reply from the local model holds several tool calls, Friday now answers every one, not only the first.
- Unit tests: 1022 passed.

## v0.2.1 (branch `refactor/v0.2.1-llama-v1-calls`)

- Friday calls llama-server's `/v1` API directly: chat, `/v1/models`, `/models/load` and `/models/unload`. `phase1/llama.py` is now a small client, with no Ollama API paths and no server probe.
- Unit tests: 1015 passed.

## v0.2.0 (branch `feat/v0.2.0-friday`)

- Renamed the project from Jarvis to Friday. "Friday" is the only wake name.
- Claude or Local (Ollama) engine, with the model named on every reply.
- Web search (ask first, automatic or off), research tasks and a usage view.
- Speech: number, symbol and pronunciation rules (`phase1/pronunciations.json`), speed, sentence pauses and talk-to-interrupt.
- New HUD layout; PowerShell scripts replace the batch files.
- Shared conversation history, caller voice lock, Hindi and Hinglish hearing and speech, "ask Claude" from the Local engine, approval for commands, and a greeting at sign-in.
- The Local engine also works with llama-server (`phase1/llama.py`); requests go to Ollama unchanged while Ollama holds the port. Set `LLAMA_SERVER_URL` to use another address. The screen now says "llama-server".
- Unit tests: 1019 passed.

## v0.1.0 (branch `feat/v0.1.0-wake-word`)

- Wake word, one long conversation and background tasks on the Claude Agent SDK.
