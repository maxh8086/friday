# Review: Friday learns from browsing, against the code of 1 January 2027

Reviewed: [the design](2026-12-29-friday-browsing-learning-design.md) (approved 29 December, not built).
Reviewers: six read-only Haiku reviewers with the EGM personas (design, codebase details, zoom out, comprehension,
implementation readiness, structural), combined and checked against the code by Sonnet.

## Gaps that would break a promise of the design

| # | Gap | Where | Fix in the plan |
|---|---|---|---|
| 1 | Only mail and calendar facts are private by themselves, and the list is written twice. A browsing fact saved without the flag would reach Claude. | `kb_store.py:28`, `kb_mcp.py:26` | A new source `browsing`, private always, one list |
| 2 | Nothing stops a learned topic reaching a web search: the local model sees private facts while unlocked and writes the search words itself. Earlier replies in the chat carry topics too. | `local_chat.py` (`_advance`, `_search`) | No web search in a reply that holds browsing material (decision D3) |
| 3 | "Local model only" is not enforced: the model server's address can be changed by a setting of the computer, and a cloud model tag is only hidden from the list. | `llama.py:14`, `local_chat.is_cloud` | Browsing material is used only with a loopback address and a model that is not a cloud tag |
| 4 | "Skip banking, health and sign-in sites" does not cover search words: a health search on a search engine is on no health site. | design only | Skip by site **and** by words, and tell the model to leave such topics out. Word lists are never complete |
| 5 | A browsing fact would be shown to the model under "Known facts the user told you", and "where did you learn that" would answer "You told me". | `kb_search.py:18`, `kb_commands.py` (the "where did you learn that" answer) | Its own heading and wording |

## Missing from the design

| # | Gap | Fix in the plan |
|---|---|---|
| 6 | There is no "primary PC": sync is not built. | Friday learns on the PC where you turn it on |
| 7 | No place for counts, for a question waiting to be asked, or for "Friday's guess" (every fact is saved as confirmed). | A `browse_topic` table for counts and questions; the guess is said in the fact's own words |
| 8 | "Forget what you learned from browsing" has no function; forgetting must also not learn the same days again. | `forget_browsing()`; the read position is kept |
| 9 | Private facts need Windows Hello and stay open for 5 minutes, so "Ask me" cannot ask at any time. | A question waits until private items are open and Friday is idle |
| 10 | How much is "looking into": no threshold, interval or limit of questions. | 3 visits on 2 days; read hourly; 1 question a day |
| 11 | How the locked Chrome file is read, and what happens to the copy. | Copy into `data\`, delete after every read and at start |
| 12 | Saying the same sentence as a learned fact returns that fact, so a later "forget browsing" would delete your own statement. | Your statement is saved as its own fact |
| 13 | The design says "OneDrive copies"; a Personal PC's copies are in Google Drive. No copies exist yet. | Wording corrected |
| 14 | Visits synced from your other devices may be in the same file. | Left out when Chrome marks them; not confirmed on a real file |

Also noted: page titles are text from the web, so the model gets no tools and its answer is checked; logs hold counts
and error types only; replies that use a learned topic are stored private and never written to the daily note.

One reviewer's point was not taken: a new link status for pending facts. A separate table is smaller and leaves every
existing fact query unchanged.
