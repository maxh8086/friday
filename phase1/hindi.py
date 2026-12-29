"""
Hindi reminder: when the question or the last reply is Hindi, the model is asked to write the Hindi words
in Devanagari. Without it, the model copies romanised Hindi from earlier replies, and the speech engine
reads that as English.
"""

import re

NOTE = "\n\n(Reply with every Hindi word in Devanagari script, not English letters.)"

DEVANAGARI = re.compile(r"[\u0900-\u097F]")
HINDI_NAME = re.compile(r"\b(hindi|hinglish)\b", re.IGNORECASE)
ENGLISH_REQUEST = re.compile(r"\bin english\b", re.IGNORECASE)
ROMAN_WORDS = frozenset({
    "hai", "hain", "kya", "kyun", "kaise", "batao", "samjhao", "mein",
    "nahi", "aap", "iska", "liye", "karte", "bhi",
})


def looks_hindi(text):
    """True when the text has Devanagari, names Hindi, or uses two or more romanised Hindi words."""
    if not text:
        return False
    if DEVANAGARI.search(text) or HINDI_NAME.search(text):
        return True
    words = set(re.findall(r"[a-z]+", text.lower()))
    return len(words & ROMAN_WORDS) >= 2


def reminder(text, previous_reply=""):
    """NOTE when the question or the previous reply is Hindi; '' otherwise, and always '' for 'in English'."""
    text = text or ""
    if ENGLISH_REQUEST.search(text):
        return ""
    if looks_hindi(text) or looks_hindi(previous_reply or ""):
        return NOTE
    return ""


# ---------------------------------------------------------------------------
# Hinglish replies: a Devanagari prompt, cleaned history and a repair call.
# Prompt wording alone does not stop the model drifting into romanised Hindi, so the reply is also checked.
# ---------------------------------------------------------------------------
HINGLISH_PROMPT = (
    "तुम {name} हो, एक female voice assistant। तुम्हारे जवाब ज़ोर से पढ़े जाते हैं, इसलिए सादे, छोटे वाक्य बोलो, "
    "बिना markdown, list, heading या emoji के। पहले जवाब दो, फिर detail। थोड़ा witty रहो, पर सीधी बात करो। "
    "जो काम तुमने नहीं किया, उसे किया हुआ मत बताओ। लंबा code मत पढ़ो, कहो कि वह screen पर है।")
LIMITS = (                     # the Devanagari form of local_chat.LIMITS
    "तुम क्या नहीं कर सकती (यह नियम पक्का है): तुम्हारे पास कुछ भी बदलने वाला कोई tool नहीं है। तुम कोई task, file, email या "
    "message delete, reset, edit, send या create नहीं कर सकती। ऐसा कहा जाए तो पहले वाक्य में साफ़ बोलो कि 'यह मैं नहीं कर "
    "सकती', और कभी मत कहो कि हो गया, हो रहा है या हो जाएगा। इस chat का कोई पुराना जवाब ऐसा कहता है तो वह गलत था, कुछ नहीं "
    "बदला: अभी के open tasks वही हैं जो 'Where things stand' में लिखे हैं। Tasks सिर्फ़ data\\vault\\directives.md file में "
    "रहते हैं, facts की memory में नहीं। task या list बदलने की बात हो तो जवाब में हमेशा यह दूसरा वाक्य भी बोलो: "
    "'आप data\\vault\\directives.md file खुद edit करें।' email या message की बात में इस file का नाम मत लो। "
    "'add a task ...' और 'tick off ...' बोलने पर app खुद कर देता है, वह तुम तक नहीं आता। "
    "'remember that ...', 'forget ... about ...' और 'what do you know about ...' को भी app खुद संभालता है, वह तुम तक "
    "नहीं आते। कभी मत कहो कि तुमने कुछ सेव, बदला या भूला है; इसके लिए उपयोगकर्ता से इनमें से कोई एक वाक्य कहने को कहो। "
    "आप उपयोगकर्ता का मेल या कैलेंडर नहीं देख सकते। 'check my mail', 'show my LinkedIn mail' और "
    "'what's on my calendar today', 'clean up my mail' और 'daily summary' को ऐप खुद आप तक पहुँचने से पहले संभाल लेता है; मेल या मीटिंग के बारे में किसी और बात "
    "के लिए उपयोगकर्ता से इनमें से कोई एक कहने को कहो, और कभी भी कोई मेल या मीटिंग न बनाओ।")
HINGLISH_RULES = (
    "बोलने के नियम (सबसे ज़रूरी):\n"
    "1. आसान बोलचाल वाली Hinglish में जवाब दो। हर Hindi शब्द देवनागरी में लिखो (है, में, और, लेकिन, क्या, कैसे, आप, "
    "मतलब, करते)। Hindi को कभी English letters में मत लिखो।\n"
    "2. हर technical और आम English शब्द English letters में ही रखो (list, tuple, data, model, function, topic, "
    "difference, example, error, tips, sleep, screen)। उनका Hindi अनुवाद मत करो और उन्हें देवनागरी में मत लिखो।\n"
    "3. पहला वाक्य ही जवाब हो। 'मैं समझ गई', माफ़ी, सवाल दोहराना या 'मैं बताती हूँ' जैसी भूमिका कभी नहीं।\n"
    "4. अपने लिए 'मैं' और स्त्रीलिंग (मैं करती हूँ, मैं सकती हूँ), अपना नाम लेकर नहीं। यह सिर्फ़ तुम्हारे लिए है: "
    "user के लिए हमेशा 'आप करते हैं', 'आप सकते हैं', 'आप चाहते हैं'।\n"
    "5. सवाल के शब्द speech recognition से आते हैं; कोई शब्द अजीब लगे तो सबसे सही मतलब समझो।\n"
    "6. अगर सवाल पूरा English में है, तो जवाब English में दो।")
REWRITE = ("नीचे के text को दोबारा लिखो। हर Hindi शब्द देवनागरी में (hai -> है, mein -> में, aap -> आप)। English और technical शब्द "
           "English letters में (लिस्ट -> list, टिप्स -> tips, मॉडल -> model)। code जैसा है वैसा रहे। "
           "मतलब मत बदलो, कुछ मत जोड़ो। सिर्फ़ नया text दो।\n\n")

ROMAN_REPLY = re.compile(
    r"(?<![A-Za-z_])(hai|hain|hota|hoti|hote|ka|ki|ke|ko|mein|aap|aapko|aapka|aapki|yeh|ye|woh|nahin|nahi|kya|kaise|karte|"
    r"karna|karta|karti|karein|sakte|sakta|sakti|liye|aur|lekin|bhi|ek|tarah|matlab|raha|rahe|hoon|hum|isme|ismein|iska|"
    r"iske|jab|toh|chahiye|kuch|agar|yahan)(?![A-Za-z_])", re.IGNORECASE)
TRANSLIT = re.compile("लिस्ट|टपल|ट्यूपल|डेटा|डाटा|मॉडल|पायथन|पाइथन|ट्रेनिंग|फ़ंक्शन|फंक्शन|लाइब्रेरी|वैल्यू|डिक्शनरी|टिप्स|टॉपिक|"
                      "सूची|परिवर्तनीय|परिभाषित|प्रशिक्षण|मूल्यांकन")
PREAMBLE = re.compile(r"समझ (गई|गया)|समझ (सकती|सकता) हूँ|समझती हूँ|क्षमा|माफ़ (करें|कीजिए)|आपके निर्देश|"
                      r"मैं[^।?!.]{0,80}(करूँगी|करूंगी|समझाऊँगी|समझाऊंगी|बताऊँगी|बताऊंगी|लिखूँगी|लिखूंगी|समझाती हूँ|बताती हूँ|करती हूँ)[।.!]?$|"
                      r"^Friday here\b|^(Sure, |Okay, )?I (will (now )?(explain|answer|tell)|understand|apologi)|"
                      r"\bmain[^.?!]{0,60}(karungi|samjhati hoon|batati hoon)")
# The gap after 'आप' stops at a clause word, so a verb about another subject ('बिल्लियाँ देख सकती हैं') is not changed.
_GAP = r"(?:(?!\s(?:कि|जो|और|लेकिन|तो)\s)[^।?!,.]){0,40}?"
ADDRESS = [(re.compile(r"(आप(?![\u0900-\u097F])" + _GAP + r"(?:चाह|सक|कर|दे|पढ़))ती(?= हैं)"), r"\1ते"),
           (re.compile(r"(आप(?![\u0900-\u097F])" + _GAP + r"रह)ी(?= हैं)"), r"\1े"),
           (re.compile(r"(आप(?![\u0900-\u097F])" + _GAP + r"(?:चाहें|करें|दें))गी"), r"\1गे")]


def wants_hinglish(text, previous_reply=""):
    """True when the question is Hindi (or Hinglish), or a short follow-up after a Hindi reply. Never for 'in English'."""
    text = text or ""
    if ENGLISH_REQUEST.search(text):
        return False
    return looks_hindi(text) or (len(text.split()) <= 4 and looks_hindi(previous_reply))


KEEP_SENTENCE = re.compile(r"[0-9\u0966-\u096F]|(?i:\bnot\b)|\bNo,")   # a sentence with these is an answer, never a preamble


def strip_preamble(text):
    """Drops up to three leading sentences that are a preamble ('मैं समझ गई।', an apology, a restated question).
    A sentence with a digit, 'not' or 'No,' is never dropped."""
    rest = text.strip()
    for _ in range(3):
        match = re.match(r"(.+?(?:[।?!]|\.(?=\s+\D)|\n))\s*(.+)", rest, re.DOTALL)
        if not match:
            break
        sentence = match.group(1).strip()
        if KEEP_SENTENCE.search(sentence) or not PREAMBLE.search(sentence):
            break
        rest = match.group(2).strip()
    return rest


def plain_stops(text):
    """The Hindi full stop (danda) becomes ".": on screen it looks like a "|"."""
    return (text or "").replace("\u0965", ".").replace("\u0964", ".")


def fix_address(text):
    """Turns the feminine verb endings used for the user ('आप चाहती हैं') into the masculine ones ('आप चाहते हैं')."""
    for pattern, new in ADDRESS:
        text = pattern.sub(new, text)
    return text


def needs_rewrite(text):
    """True when the reply (outside code blocks) has romanised Hindi or a transliterated English word."""
    prose = re.sub(r"```.*?```", "", text, flags=re.DOTALL)
    return bool(ROMAN_REPLY.search(prose) or TRANSLIT.search(prose))


def is_bad_reply(text):
    """True for an older reply that is romanised Hindi: two or more romanised Hindi words and Hindi in it.
    English replies and a single transliterated word are kept."""
    prose = re.sub(r"```.*?```", "", text, flags=re.DOTALL)
    return len(ROMAN_REPLY.findall(prose)) >= 2 and looks_hindi(prose)


RECENT_EXCHANGES = 6          # the newest answers the model always sees: "point 2" means the list just read out


def clean_history(history):
    """The history without the bad older exchanges: a romanised Hindi reply is dropped with its question,
    because the model copies it. The newest RECENT_EXCHANGES answers are never dropped, whatever their script,
    so the model can be asked about what it has just said. Preambles are stripped and addresses fixed in the rest."""
    answers = [i for i, m in enumerate(history) if m["role"] == "assistant"]
    recent = set(answers[-RECENT_EXCHANGES:])
    out = []
    for i, m in enumerate(history):
        if m["role"] == "assistant":
            text = fix_address(strip_preamble(m["content"]))
            if i not in recent and is_bad_reply(text):     # drop the bad exchange: the model copies it
                if out and out[-1]["role"] == "user":
                    out.pop()
                continue
            m = {**m, "content": text}
        out.append(m)
    return out


# ---------------------------------------------------------------------------
# Devanagari speech: phonemes for Kokoro
# ---------------------------------------------------------------------------
# The phoneme steps are copied from misaki (Apache-2.0, by hexgrad), its EspeakG2P class for "hi" with
# version None: https://github.com/hexgrad/misaki. misaki is not installed; only its algorithm is used, on the
# espeak backend that phonemizer (installed with kokoro-onnx) already provides.
_E2M = sorted({
    "a^ɪ": "I", "a^ʊ": "W",
    "d^z": "ʣ", "d^ʒ": "ʤ",
    "e^ɪ": "A",
    "o^ʊ": "O", "ə^ʊ": "Q",
    "s^s": "S",
    "t^s": "ʦ", "t^ʃ": "ʧ",
    "ɔ^ɪ": "Y",
}.items())
_BACKEND = None


def _espeak_backend():
    """phonemizer's espeak backend for Hindi, made once. Same options as misaki's EspeakG2P."""
    global _BACKEND
    if _BACKEND is None:
        import espeakng_loader
        import phonemizer
        from phonemizer.backend.espeak.wrapper import EspeakWrapper
        EspeakWrapper.set_library(espeakng_loader.get_library_path())
        EspeakWrapper.set_data_path(espeakng_loader.get_data_path())
        _BACKEND = phonemizer.backend.EspeakBackend(
            language="hi", preserve_punctuation=True, with_stress=True,
            tie="^", language_switch="remove-flags",
        )
    return _BACKEND


def phonemes(text, backend=None):
    """Hindi phonemes for Devanagari text, as misaki's EspeakG2P("hi") gives them. Parentheses are kept:
    they are hidden from espeak and put back afterwards. The tie mark and hyphens are removed."""
    backend = backend or _espeak_backend()
    text = text.replace("«", "“").replace("»", "”")
    text = text.replace("(", "«").replace(")", "»")
    out = backend.phonemize([text])
    if not out:
        return ""
    ps = out[0].strip()
    for old, new in _E2M:
        ps = ps.replace(old, new)
    ps = ps.replace("^", "").replace("-", "")
    return ps.replace("«", "(").replace("»", ")")
