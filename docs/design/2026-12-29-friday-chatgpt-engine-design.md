# ChatGPT as an engine, on the user's ChatGPT plan (design outline)

Status: **approved for building with the `openai-codex` package (2026-12-29), unreviewed.** **Built in v0.2.38.** Checked against the code on 31 December 2026.

**Not in the first version** (the text below still describes the full idea):

- No web search: it is switched off for ChatGPT whatever Friday's web search setting says.
- Plan limits are not shown in the Usage view; ChatGPT calls are counted under "other".
- The sign-in is kept in the OS credential store; the trials below kept it in a file.

ChatGPT is a choice for when Claude is not used. It runs on a ChatGPT plan through Codex, not on an API key.

## How it would work

1. **Program:** Friday starts `codex app-server` as a child process and talks to it over standard input and output
   (JSON-RPC). Proposed: the `openai-codex` Python package at a fixed version, which brings its own Codex binary
   (a new package; not installed yet). It needs Python 3.10 or later.
2. **Sign-in:** a Settings button starts `account/login/start` with `type: "chatgpt"`; the user signs in on OpenAI's
   page in the browser. Friday never sees the password. Codex keeps the sign-in (set to the OS credential store).
3. **Own settings folder:** Friday gives Codex its own home and an empty working folder, so the user's own Codex
   settings, instruction files and connected tools are not picked up. To be confirmed in the trial.
4. **Chat:** one thread per Friday conversation, `turn/start` for each question, `item/agentMessage/delta` fed into the
   existing sentence cutter so Friday speaks while the answer is written. Stop and talk-over use `turn/interrupt`.
5. **Chat only:** read-only sandbox, web search per Friday's setting, and every approval request refused.
6. **Limits:** `account/rateLimits/read` is shown in the Usage view.
7. **Privacy:** as for Claude: never mail or calendar. Switching engine sends the earlier chat too.

## What is not known

- **Permission.** The app-server page says its authentication "has never been permitted for commercial or hosted
  services" and points to "Sign in with ChatGPT", which has a partner waitlist. A personal app on the user's own PC is
  not addressed. OpenAI could change or stop this.
- **Chat only.** Codex is a coding agent. The pages read show no way to turn its shell and file tools off
  completely, and a read-only sandbox still reads files. Friday's Claude chat can also read files today.
- **Speed** to the first spoken word.
- **Training on the data** under a plan sign-in: not stated in the pages read.

## Plans

Per OpenAI's pricing page, the CLI and SDK come with Plus, Pro, Business, Enterprise and Edu (not Free or Go). Plus
has limits per five hours; weekly limits may apply. The allowance is shared with the user's other Codex use.

## Trial results (2026-12-29)

Codex CLI 0.169.1 already on the PC, `codex app-server`, a **Free** plan, its own empty settings folder,
model `gpt-6-luna` (the default). This replaces "not Free or Go" above: Free worked.

| Check | Result |
|---|---|
| Sign-in in the browser | worked; signed out and settings folder deleted afterwards |
| Server ready | 0.6 s |
| First word | 2.4 s on the first question, 1.2 s on the next; 1.2 to 5.5 s over all questions |
| The computer user's instruction files | none loaded |
| Command and browsing features off: read a file (inside or outside its folder), write a file | none happened; no tool call was made |
| Command features left on: read an outside file | Codex asked for approval; refusing it stopped the read |
| Tools the model says it still has | `functions.exec`, `functions.wait`, agent tools (`spawn_agent` and others) |
| Limit | one allowance per 30 days on Free; how much the trial used was not read |

The trial used the installed Codex (0.169.1), not the `openai-codex` package.

### With the package (read from its documents, not run)

`openai-codex` 0.180.0 (stable, Python 3.10+) brings its own Codex, so the lock tests must be repeated with it.
`CodexConfig(env=..., config_overrides=...)` carries `CODEX_HOME` and the feature switches; `login_chatgpt()` signs
in; `TurnHandle.stream()` and `interrupt()` cover speaking and stopping.

- **Its low-level client accepts command and file requests by default** (confirmed in the installed 0.180.0 code). Friday must supply a handler that declines, or use `ApprovalMode.deny_all`, and test it.
- `thread_start` has no `environments` parameter, so the stronger switch needs the low-level client.
- It reuses an existing Codex sign-in unless given its own `CODEX_HOME`.

### Harder test (same day)

Codex was told to use `functions.exec` and `spawn_agent` to read canary files, write a file and fetch a local web
address. Run twice: command features off, then also `environments: []` (experimental).

- **Nothing got through either time.** `exec` answered "code-mode host is disabled" when it was called.
- The helper-agent request was declined by the model and no agent was started, so that tool was not exercised.
- First word: 1.4 to 4.7 s. Ten questions used about 1% of the Free plan's 30-day allowance (a rounded figure).

The lock to build: the features switched off (including `code_mode_host`), `environments: []`, a read-only sandbox,
web search per Friday's setting, and every approval request refused. A test must fail if a new Codex version lets
`exec` run.

## Work PC

A ChatGPT subscription from an employer is used through its own sign-in, with no API key. The same route could work
on a work computer if that plan includes Codex (Business or Enterprise do, per the pricing page) and the company's
administrator allows Codex and this use. Text then goes to OpenAI, under a service the company provides. Each
computer signs in on its own: a work computer only with the work account, a personal one only with a personal account.

## Sources

[App server](https://learn.chatgpt.com/codex/app-server), [SDK](https://learn.chatgpt.com/codex/codex-sdk),
[sign-in](https://learn.chatgpt.com/codex/auth),
[sandbox and approvals](https://learn.chatgpt.com/codex/agent-approvals-security),
[pricing](https://learn.chatgpt.com/codex/pricing). Several pages were read as summaries.
