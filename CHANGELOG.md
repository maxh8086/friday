# Changelog

## v0.2.9 (branch `fix/v0.2.7-ws-token`)

- The HUD socket (`/ws`) now needs a good `Origin` and a per-run key. A missing or other `Origin` is refused (1008). A good `Origin` without the right `key` is closed with 4401 before any message is sent, and the client is never added to the clients list, so it cannot answer a command.
- The key is random at each start (`WS_TOKEN`). Friday opens the HUD with a private link (`http://localhost:8765/#key=...`); the key is in the `#fragment`, which the browser never sends to the server. The HUD saves it in `localStorage`, removes it from the address bar, and reconnects when a new link is pasted into an open tab.
- Typing `http://localhost:8765` works only in a browser that has already opened Friday's link during this run. Friday never logs the key, writes it to a file, or serves it in a page.
- Unit tests: 1036 passed.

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
