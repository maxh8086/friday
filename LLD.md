# Friday: low-level design notes

Proposed voice and model techniques, compared with what Friday does today. Written 2026-12-28 against v0.2.23; the rows about replies, delegation and reminders were rechecked on 31 December 2026 (v0.2.101), the rest were not.

**How to read it:** "Yes", "Partly" and "No" are from reading the code and the running llama-server setup. Effects on speed, memory or quality are **not measured** unless a number says so. Claims about outside products come from their published pages.

## Present setup in one view

| Part | Today |
| --- | --- |
| Audio in and out | Python (`sounddevice`) on this computer. The browser HUD only shows and controls; no audio passes through it. |
| Turn taking | Wake word "Friday" or Talk. Your turn ends after a set quiet (`end_wait`, 2 s by default), judged by loudness. |
| Speech detection | Loudness threshold for listening and talk-over; faster-whisper's VAD checks a clip before it is transcribed. |
| Barge-in | `bargein.py` measures the echo of Friday's own voice; `voicelock.py` can ignore other speakers. |
| Models | One llama-server (llama.cpp b11712, CUDA build) in router mode, one model loaded at a time (`--models-max 1`). Claude as an optional engine. |
| Reply speech | Spoken sentence by sentence while the model writes (`sentence_stream.py`), Kokoro TTS. |

## Comparison

| Proposed | In Friday? | Today | Recommendation |
| --- | --- | --- | --- |
| Turn-based dialogue with VAD and barge-in | Yes | See above. End of turn is loudness plus a fixed quiet, not the meaning of the words. | Try a real VAD or a turn-detection model for end of turn. Medium. |
| Full-duplex parallel audio and video | No | Listens while speaking only to catch an interruption. No video or screen input. | Not now. It needs a speech-to-speech model; local text models here do not do that. |
| Configurable reasoning depth | No | Thinking is off in every local call (`enable_thinking: false`). | Allow it only for background work (research refine), with a `max_tokens` cap. Small. |
| Asynchronous tool calling | Partly | Background tasks and research run beside the conversation. The Local engine's `web_search` blocks the turn. | Say a short "checking" line first (already done for yes/no searches). Small. |
| Proactive audio or video | Partly | Speaks on its own for the sign-in greeting and finished tasks or research. | Reminders (v0.2.25) add the main everyday case. |
| SynthID watermarking | No | Kokoro output is not watermarked. | Not needed for a private assistant. |
| Cap on reply length | No | No `max_tokens` on the chat reply; only a time limit. The short action-picking call (`intent.py`) is capped. | Add a cap. Small. |
| Keep thought blocks out of history | Yes | `reasoning_content` is never read; only the final answer is stored. | Keep as is. |
| llama.cpp build at or after b8738 | Yes | b11712. | Nothing to do. |
| KV cache in `q8_0` | Yes | See below. | Nothing to do. |
| Delegation from model A to model B as a tool | Partly | "Ask Claude" hands a question over when you say so. Research passes a draft from one local model to another. Since v0.2.98 the local model can offer it itself (`ask_claude`), and Friday asks first. | Built. |
| Orchestrator alternating two local endpoints | No | Not needed by any current feature. | No. |
| Shared state store with compact diffs | Partly | Conversations are JSON files; the last 20 exchanges are sent as text. | Only worth it with two cooperating models. A rolling summary of old turns would cut prefill (not measured). |
| `thinking=False` for hearing and simple replies | Yes | `hearing.py`, `local_chat.py`. | Keep. |
| `thinking=True` for hard tool calls | No | | See "reasoning depth" above. |
| Browser WebRTC client with LiveKit | No | The HUD uses a plain WebSocket with a per-run key. | Not now. See below. |

## KV cache type

`--cache-type-k q8_0 --cache-type-v q8_0` with flash attention is already set for every preset in the llama-server `models.ini` (`[*]` section), and `phase1/models.sample.ini` is the starting point for it. The running Gemma 4 process shows the same flags.

`q8_0` stores the cache in about half the memory of the default `f16`. Going lower (`q4_0`) would save more and risks worse answers; there is no reason to try it unless a larger context stops fitting.

## A second small model beside Gemma

The development machine has an 8 GB NVIDIA laptop GPU and an AMD integrated GPU. With Friday running, about 4.9 GB of the NVIDIA memory is in use.

- **One server, two models:** `--models-max 2` would load both on the NVIDIA card. Research can load a 9B model, so headroom matters.
- **The AMD GPU:** the CUDA build cannot use it. It needs a second llama-server from the Vulkan build, on its own port, pinned with `--device`. The integrated GPU shares system memory.
- **CPU:** a 270M model is small enough to run there with no GPU at all.

| Model | What the model card says | Fit for Friday |
| --- | --- | --- |
| [FunctionGemma 270M](https://huggingface.co/google/functiongemma-270m-it) | Meant to be fine-tuned for one set of functions, not to chat. Evaluated on English prompts only. Licence must be accepted on Hugging Face. | Could turn free phrasing into Friday's commands, which are regular expressions today (`router.py`). Needs fine-tuning, and Hindi and Hinglish are doubtful. |
| [Qwen3 1.7B](https://huggingface.co/Qwen/Qwen3-1.7B) | Apache 2.0, tool calling, over 100 languages (Hindi not named), thinking can be switched off. | A lighter general tool caller. Nothing today needs one. |
| Qwen3 4B "if dropping Gemma mmproj" | | Not advised: the projector is what lets Gemma hear, including Hinglish. |

**Recommendation:** not now. Reminders and other commands work with rules, which answer at once and cost nothing. If loose phrasing becomes a real problem, test FunctionGemma on the CPU against a written list of commands before spending GPU memory.

## WebRTC and LiveKit

[LiveKit Agents](https://docs.livekit.io/agents/) offers turn detection, interruption handling and a browser or phone client. In Friday the microphone and speaker belong to the Python process, so adopting it means moving the whole audio path into a LiveKit agent and running a LiveKit server.

- **Worth it when:** you want to talk to Friday from a phone or another computer ([issue 9](https://github.com/maxh8086/friday/issues/9)), or want the browser's echo cancellation for full duplex on speakers.
- **Not worth it for:** one user at the same computer, which is Friday today.
- **Security:** signing tokens in the page with the `--dev` keys (`devkey` / `secret`, see [local self-hosting](https://docs.livekit.io/home/self-hosting/local/)) means anyone who can read the page can make tokens. Keep that to localhost experiments; mint tokens on the server otherwise.

## Gemini Live models

[Gemini Live 1 and Live Duplex 1](https://blog.google/innovation-and-ai/models-and-research/gemini-models/gemini-live-duplex-1/) are turn-based and full-duplex cloud voice models; a newer [Gemini 3.8 Live](https://aistudio.google.com/docs/models/gemini-3.8-live) is also published. `gemini-4-live` appears in a developer skill file; I did not confirm it on an official model page. Their audio output carries a SynthID watermark.

Using any of them sends your voice to Google, which breaks Friday's promise that your voice stays on your computer. If wanted, it should be a separate engine you choose, never a default.

## Suggested order

1. `max_tokens` cap on local calls (small).
2. Better end-of-turn detection (medium). It would let the quiet wait be short without cutting off a thinking pause.
3. Thinking for research refine, capped, and measured before keeping it (small).
4. Delegation tool for the local model (built, v0.2.98).
5. LiveKit, only together with the phone app.
