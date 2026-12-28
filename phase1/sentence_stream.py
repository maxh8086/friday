"""The sentence cutter of a streamed reply, shared by the Local engine (local_chat.py) and Claude (brain.py).
Text deltas go in; each complete sentence comes out once, through on_sentence, as it is written. A round that
starts like a tool call, mentions one, or has a code fence passes no more text (blocks_stream)."""

import re

import normalizer


def blocks_stream(text):
    """True once a round can no longer pass its text on: it starts like a tool call, mentions one, or has a code fence."""
    compact = re.sub(r"\s+", "", text)
    return (compact[:1] in ("<", "{", "[") or "web_search" in compact or "tool_call" in text
            or "```" in text or "<|" in text)


class Sentences:
    """Hands out the complete sentences of one round as they are streamed (LocalChat.turn, on_sentence).
    A sentence is complete when another has started, or when the stream has ended (end())."""

    def __init__(self, on_sentence):
        self.on_sentence = on_sentence
        self.text = ""        # the content streamed so far
        self.done = 0         # text[:done] has been handed out
        self.passed = []      # the pieces handed out
        self.open = True      # False once the round can no longer pass text (a tool call, a fence, a tool delta)

    def delta(self, delta):
        """One streamed delta dict (choices[0].delta)."""
        if delta.get("tool_calls"):
            self.open = False
            return
        if not self.open or not delta.get("content"):
            return
        self.text += delta["content"]
        if blocks_stream(self.text):
            self.open = False
            return
        rest = self.text[self.done:]
        parts = normalizer.split_sentences(rest)
        if len(parts) < 2:
            return
        start = rest.index(parts[0])
        cut = rest.index(parts[1], start + len(parts[0]))
        self._pass(rest[:cut])
        self.done += cut

    def end(self):
        """The stream has ended and this round is the answer: the last sentence is complete now."""
        if self.open and self.text[self.done:].strip():
            self._pass(self.text[self.done:])
            self.done = len(self.text)

    def _pass(self, piece):
        text = piece.strip()
        if text:
            self.passed.append(text)
            self.on_sentence(text)

    def consumed(self):
        """The text handed out, as it reads at the start of the reply (no surrounding spaces)."""
        return self.text[:self.done].strip()
