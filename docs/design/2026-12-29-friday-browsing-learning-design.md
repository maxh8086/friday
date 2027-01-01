# Friday learns from browsing (design outline)

Status: **approved 2026-12-29, reviewed and built 2027-01-01** ([review](2027-01-01-browsing-learning-review.md), [plan](../superpowers/plans/2027-01-01-browsing-learning.md)). Not tried on a real Chrome file or a real model. Where this outline differs from the plan (no first-start question, no primary PC), the plan is what was built. Plan item 4.2.

## What it is for

Friday learns what the user is working on from Chrome's history, mainly web searches, and uses it to know what the
user already understands.

## Proposed design

- **Source:** the `History` database in the chosen Chrome profile
  (`%LOCALAPPDATA%\Google\Chrome\User Data\<profile>`): search terms, page titles, times. Friday reads a copy.
  This is Chrome's internal format, so a Chrome update can break it. Chrome's supported way is an extension
  (`chrome.history`), which needs installing and may be blocked by a company. Edge is not checked yet.
- **One named profile per PC**, chosen by the user. A work Chrome signed in to a personal account would otherwise
  bring personal history onto the work PC.
- **Taken:** search words, page title, site name, time. No full addresses, no page content.
- **Skipped:** banking, health and sign-in sites, plus sites the user lists. Chrome keeps no incognito history.
- **Stays local:** only the model on the PC reads it. Never sent to Claude or ChatGPT.
- **Saved:** topics and counts, not the history itself, marked private in the memory database.
- **Looking something up is not understanding it.** Friday records "you have been looking into X". What happens next
  is the user's preference:
  - **Ask me** (default): Friday asks before saving it as known: "Do you know X now, or still learning?"
  - **Save automatically:** saved without asking, marked as Friday's guess, so Friday says "I think you know X" and
    the user can correct it.
- Page titles are text from the web: they are handled as data and can start no action.
- **Controls:** off until turned on; pause; "forget what you learned from browsing".
- Only the primary PC learns. Whether Chrome sync brings other devices' visits into that file is not confirmed.

## Choosing

The choice is made at first start and can be changed in Settings.

- On first start, each PC asks: learn from browsing (off unless chosen), which Chrome profile, and **Ask me** or
  **Save automatically**. The Work or Personal choice of the sync design is on the same screen.
- Settings changes all of these later, except Work or Personal, which starts an empty memory.
- On a Work PC the screen says that reading work browsing should have the company's agreement.
- A Work PC can turn it on too. What Friday saves stays on the PC and, once sync is built, in that profile's memory copies. Web search is different: its words go to public search engines, so nothing learned
  from browsing is ever added to a search.

## Sources

- [Chrome user data folder](https://chromium.googlesource.com/chromium/src/+/main/docs/user_data_dir.md)
- [Chromium history code](https://chromium.googlesource.com/chromium/src/+/main/components/history/core/browser/)
- [chrome.history](https://developer.chrome.com/docs/extensions/reference/api/history)
