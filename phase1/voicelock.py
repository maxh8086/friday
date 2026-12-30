"""
Caller voice lock: while Friday is talking with one caller, follow-ups, talk-over and wake words from
another voice are ignored.

Saying "Friday" while idle starts a lock from the wake clip. The first command of at least 1 s is averaged
into the voice print. While locked, a clip is accepted when its voice matches (cosine similarity against the
print): 0.30 with the wake clip alone, 0.50 once a command is included. Clips under 1 s are not checked for
voice, except when they say the name. "stop" is always obeyed (the caller checks that). The lock ends when
Friday returns to idle or on "close". Voice prints stay in memory and are never written to disk; a rejected
clip is logged with its score only, never its audio.

Learning the owner's voice (speakers.py) uses the same speaker model. That print is kept apart from the lock's
in-memory prints: it is saved protected with Windows DPAPI in data\\voice_owner.bin, and only when enrolled.

This is a noise filter, not a security control. The model is the speaker embedding in
models\\speaker\\wespeaker_en_voxceleb_CAM++.onnx, run through sherpa-onnx.
"""

import logging
from pathlib import Path

import numpy as np

log = logging.getLogger("friday")

MODEL_PATH = Path(__file__).resolve().parent / "models" / "speaker" / "wespeaker_en_voxceleb_CAM++.onnx"
WAKE_THRESHOLD = 0.30     # cosine similarity needed against the wake clip alone
COMMAND_THRESHOLD = 0.50  # once a command is included in the print
MIN_SECONDS = 1.0         # shorter clips are not checked for voice (except a clip that says the name)
FRAME_SECONDS = 0.02      # blocks of this length decide where the speech is
VOICED_FLOOR = 0.005      # a block quieter than this is silence, whatever the clip's peak
VOICED_RATIO = 0.15       # ... and so is a block under this share of the clip's loudest block

_warned = set()


def _warn_once(key, text):
    if key not in _warned:
        _warned.add(key)
        log.warning(text)


def speech_part(audio, rate, skip_head=0.0):
    """The voiced part of a clip: quiet blocks at either end are dropped, and skip_head seconds from the start
    first (a barge capture starts with Friday's own echo). Empty when nothing in it is voiced."""
    samples = np.asarray(audio, np.float32).ravel()[int(skip_head * rate):]
    frame = max(1, int(FRAME_SECONDS * rate))
    count = len(samples) // frame
    if count == 0:
        return samples[:0]
    blocks = samples[:count * frame].reshape(count, frame).astype(np.float64)
    levels = np.sqrt(np.mean(blocks ** 2, axis=1))
    peak = float(levels.max())
    voiced = np.nonzero(levels >= max(VOICED_FLOOR, VOICED_RATIO * peak))[0]
    if peak <= 0.0 or voiced.size == 0:
        return samples[:0]
    return samples[voiced[0] * frame:(voiced[-1] + 1) * frame]


def load_embedder(path=MODEL_PATH):
    """Returns embed(audio, rate) -> vector, or None when sherpa-onnx or the model is missing or cannot load (logged once)."""
    try:
        import sherpa_onnx
    except Exception as error:
        _warn_once("package", f"Voice lock off (and voice learning): sherpa-onnx is not available ({error}). Friday works without it.")
        return None
    if not Path(path).is_file():
        _warn_once("model", f"Voice lock off (and voice learning): speaker model not found at {path}. Friday works without it.")
        return None
    try:
        config = sherpa_onnx.SpeakerEmbeddingExtractorConfig(model=str(path), num_threads=1, debug=False,
                                                             provider="cpu")
        extractor = sherpa_onnx.SpeakerEmbeddingExtractor(config)
    except Exception as error:      # a partial or corrupt download: Friday starts without the lock
        _warn_once("load", f"Voice lock off (and voice learning): the speaker model could not be loaded ({type(error).__name__}). "
                           "Friday works without it.")
        return None

    def embed(audio, rate):
        stream = extractor.create_stream()
        stream.accept_waveform(rate, np.asarray(audio, np.float32))
        stream.input_finished()
        if not extractor.is_ready(stream):
            return None
        return np.asarray(extractor.compute(stream), np.float64)

    return embed


class VoiceLock:
    def __init__(self, embed=None):
        self.embed = embed            # embed(audio, rate) -> vector, or None
        self.locked = False
        self.last_score = None        # the last cosine score, for the log only
        self._vectors = []            # unit vectors: the wake clip, then at most one command
        self._template = None         # unit vector: the average of _vectors
        self._has_command = False

    @property
    def available(self):
        return self.embed is not None

    def _unit(self, audio, rate):
        if self.embed is None:
            return None
        try:
            vector = self.embed(audio, rate)
        except Exception as error:
            log.warning("Voice lock: could not read a clip (%s)", type(error).__name__)
            return None
        if vector is None:
            return None
        vector = np.asarray(vector, np.float64).ravel()
        if not np.all(np.isfinite(vector)):
            return None
        norm = float(np.linalg.norm(vector))
        return None if norm == 0.0 else vector / norm

    def _set_template(self):
        mean = np.mean(np.stack(self._vectors), axis=0)
        norm = float(np.linalg.norm(mean))
        self._template = mean / norm if norm else None

    def start(self, audio, rate, skip_head=0.0):
        """Lock from the wake clip (its speech, see speech_part). Returns False when there is no embedder or the
        clip gives no voice."""
        if not self.available:
            return False
        speech = speech_part(audio, rate, skip_head)
        vector = self._unit(speech, rate) if len(speech) else None
        if vector is None:
            return False
        self._vectors = [vector]
        self._has_command = False
        self._set_template()
        self.locked = True
        return True

    def add_command(self, audio, rate):
        """Average the first command of at least MIN_SECONDS into the print. Returns True when it was added."""
        if not self.locked or self._has_command:
            return False
        speech = speech_part(audio, rate)                 # the voiced part only: silence and echo do not count
        if len(speech) / rate < MIN_SECONDS:
            return False
        vector = self._unit(speech, rate)
        if vector is None:
            return False
        self._vectors.append(vector)
        self._has_command = True
        self._set_template()
        return True

    def accepts(self, audio, rate, names_friday=False, skip_head=0.0):
        """True when the clip may be heard. Not locked: always. A short clip (its speech, see speech_part):
        always, unless it says the name. skip_head drops the first seconds, e.g. a barge capture's echo."""
        if not self.locked or not self.available:
            return True
        speech = speech_part(audio, rate, skip_head)
        if len(speech) / rate < MIN_SECONDS and not names_friday:
            return True
        vector = self._unit(speech, rate) if len(speech) else None
        if vector is None or self._template is None:
            self.last_score = None
            log.info("voice lock: clip rejected (no voice read)")
            return False
        self.last_score = float(np.dot(self._template, vector))
        threshold = COMMAND_THRESHOLD if self._has_command else WAKE_THRESHOLD
        accepted = self.last_score >= threshold
        if not accepted:
            log.info("voice lock: another voice ignored (score %.2f, needs %.2f)", self.last_score, threshold)
        return accepted

    def snapshot(self):
        """An opaque copy of the print (template and threshold), kept with an open question. None when not locked
        or when there is no print. The copy lives in memory only and works after end()."""
        if not self.locked or not self.available or self._template is None:
            return None
        threshold = COMMAND_THRESHOLD if self._has_command else WAKE_THRESHOLD
        return (self._template.copy(), threshold)

    def confirms(self, print_, audio, rate, names_friday=False):
        """True only when the clip may confirm: at least MIN_SECONDS of speech (or it says the name) and a voice
        that matches the copied print. Unreadable audio or no print: False. Works after end()."""
        if print_ is None or audio is None:
            return False
        template, threshold = print_
        speech = speech_part(audio, rate)
        if len(speech) / rate < MIN_SECONDS and not names_friday:
            return False
        vector = self._unit(speech, rate) if len(speech) else None
        if vector is None:
            return False
        return float(np.dot(template, vector)) >= threshold

    def end(self):
        """Release the lock and forget the voice print."""
        self.locked = False
        self._vectors = []
        self._template = None
        self._has_command = False
