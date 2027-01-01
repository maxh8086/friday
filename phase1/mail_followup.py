"""
Mail follow-ups (v0.2.63): what a spoken request means while mail is on the screen. "read the second one", "the one
about the electricity bill", "tell me more", "next one", "archive it". Fixed phrases and matching in Friday's own code,
on the sender and subject shown; no model chooses a mail. Nothing here calls Google or a model, and nothing is logged
or stored. server.py holds the screen (mail_focus) and acts on what this module says.
"""

import re
import string

import mail_groups

_ORDER = {"first": 0, "second": 1, "third": 2, "fourth": 3, "fifth": 4, "sixth": 5, "seventh": 6, "eighth": 7,
          "ninth": 8, "tenth": 9, "last": -1}
_HI_ORD = {"पहला": 0, "पहले": 0, "पहली": 0, "दूसरा": 1, "दूसरे": 1, "दूसरी": 1, "तीसरा": 2, "तीसरे": 2,
           "तीसरी": 2, "चौथा": 3, "चौथे": 3, "चौथी": 3, "पाँचवाँ": 4, "पांचवां": 4, "पाँचवें": 4, "पांचवें": 4,
           "पाँचवीं": 4, "पांचवीं": 4, "आखिरी": -1, "आख़िरी": -1, "आखरी": -1}
_HINGLISH = {"pehla": 0, "pehle": 0, "dusra": 1, "teesra": 2, "chautha": 3, "paanchwa": 4, "chhatha": 5,
             "saatwa": 6, "aathwa": 7, "nauwa": 8, "daswa": 9, "aakhri": -1}
_STOP = {"mail", "mails", "email", "emails", "one", "the", "from", "about", "of", "my", "a", "company"}

_VERB = r"(?:read|open|explain|show)(?: me)?"
_NOUN = r"(?:one|mail|email)"
_ORD = r"(?:" + "|".join(_ORDER) + r"|[1-9]\d?(?:st|nd|rd|th))"
_HI_ORD_RE = "|".join(sorted(_HI_ORD, key=len, reverse=True))
_HINGLISH_RE = "|".join(sorted(_HINGLISH, key=len, reverse=True))
_HI_VERB = r"(?:पढ़ो|खोलो|बताओ|समझाओ)"
_HINGLISH_VERB = r"(?:padho|kholo|batao|samjhao)"
_IT_WORD = r"(?:it|that|this)"

# "the second one", "read number 3", "what does the first mail say", "पहला मेल पढ़ो", "pehla mail padho"
_NTH = [re.compile(p) for p in (
    rf"(?:{_VERB} )?(?:the )?(?P<o>{_ORD}) {_NOUN}",
    rf"{_VERB} number (?P<o>[1-9]\d?)",
    rf"what (?:is|does) the (?P<o>{_ORD}) {_NOUN}(?: about| say)?",
    rf"(?P<o>{_HI_ORD_RE})(?: वाला| वाली)? (?:(?:ईमेल|मेल) )?{_HI_VERB}",
    rf"(?P<o>{_HINGLISH_RE})(?: wala| wali)? (?:(?:mail|email|mel) )?{_HINGLISH_VERB}",
)]
# "the one about X", "explain the X one", "the mail from X", "X wala mail padho", "X वाला मेल पढ़ो"
_ABOUT = [re.compile(p) for p in (
    rf"(?:{_VERB} )?the (?:one|mail|email) (?:about|from) (?P<x>.+)",
    rf"{_VERB} the (?P<x>.+?) {_NOUN}",
    rf"(?P<x>.+?) (?:wala|wali|wale) (?:mail|email|mel) {_HINGLISH_VERB}",
    rf"(?P<x>.+?) वाला (?:मेल|ईमेल) {_HI_VERB}",
)]
_IT = [re.compile(p) for p in (
    rf"(?:read|open|explain) {_IT_WORD}(?: mail| email| one)?",
    rf"tell me more(?: about)?(?: {_IT_WORD})?",
    rf"what (?:does|is) {_IT_WORD}(?: say| about)?",
    rf"what is in {_IT_WORD}",
    r"इसमें क्या लिखा है",
    r"और बताओ",
    r"इसे पढ़ो",
    r"isme kya likha hai",
    r"aur batao",
)]
_NEXT = [re.compile(p) for p in (
    rf"(?:(?:read|open|show|explain) (?:me )?the )?next {_NOUN}",
    r"agla (?:mail|email|one)(?: padho| kholo| batao| samjhao)?",
    r"अगला (?:मेल|ईमेल)(?: पढ़ो| बताओ)?",
)]
_ACTION = [(re.compile(p), name) for p, name in (
    (rf"archive {_IT_WORD}(?: mail| email)?", "archive"),
    (rf"(?:delete|trash) {_IT_WORD}(?: mail| email)?", "trash"),
    (rf"mark {_IT_WORD}(?: mail| email)? (?:as )?read", "read"),
    (rf"skip {_IT_WORD}(?: mail| email)?", "skip"),
    (r"ise archive karo", "archive"),
    (r"ise delete karo", "trash"),
    (r"इसे आर्काइव करो", "archive"),
    (r"इसे हटाओ", "trash"),
    (r"इसे पढ़ा हुआ करो", "read"),
    (r"इसे छोड़ दो", "skip"),
) ] + [(re.compile(p), name) for p, name in mail_groups.SINGULAR_ACTIONS]   # Hindi and Hinglish, with or without an object

# Sentences. English, then Hindi.
LINES = {
    "which": ("Which one? Say the first, the second, or a name.", "कौन सा? पहला, दूसरा, या नाम बताओ।"),
    "no_more": ("That was the last one on the screen.", "वह स्क्रीन पर आखिरी था।"),
    "protected": ("That mail is protected, so I won't delete it.", "यह मेल सुरक्षित है, इसलिए मैं इसे नहीं हटाऊँगी।"),
    "check_first": ("Say 'check my mail' first, then say this again.",
                    "पहले 'check my mail' बोलें, फिर यह दोबारा बोलें।"),
}
_MAIL_WORD = re.compile(r"मेल|ईमेल|\bmail\b|\bemail\b|\bmel\b", re.IGNORECASE)
_ASK = {"archive": ("Archive the mail from {sender}?", "{sender} का मेल archive करूँ?"),
        "trash": ("Move the mail from {sender} to Trash?", "{sender} का मेल Trash में डालूँ?"),
        "read": ("Mark the mail from {sender} read?", "{sender} का मेल पढ़े हुए कर दूँ?"),
        "skip": ("Skip the mail from {sender}?", "{sender} का मेल छोड़ दूँ?")}


def _index(token):
    """0-based index of a spoken ordinal or number; -1 for the last one."""
    if token in _ORDER:
        return _ORDER[token]
    if token in _HI_ORD:
        return _HI_ORD[token]
    if token in _HINGLISH:
        return _HINGLISH[token]
    return int(re.match(r"\d+", token).group()) - 1


def request(text):
    """("nth", index) with -1 for the last, ("about", words), ("it",), ("next",) or ("action", name), or None when the
    words are not a request about the mail on the screen. Full matches only: a longer sentence is not one."""
    t = mail_groups._clean(text).replace("’", "'")
    t = re.sub(r"\bwhat'?s\b", "what is", t)            # "what's the second one about" is "what is ..."
    for pattern in _NTH:
        match = pattern.fullmatch(t)
        if match:
            return ("nth", _index(match.group("o")))
    if any(pattern.fullmatch(t) for pattern in _NEXT):
        return ("next",)
    for pattern in _ABOUT:
        match = pattern.fullmatch(t)
        if match:
            return ("about", re.sub(r"^the ", "", match.group("x").strip()))
    if any(pattern.fullmatch(t) for pattern in _IT):
        return ("it",)
    for pattern, name in _ACTION:
        if pattern.fullmatch(t):
            return ("action", name)
    return None


def _tokens(text):
    """The lower-case words of a text, outer punctuation removed (Hindi letters and marks kept)."""
    return [w.strip(string.punctuation + "।") for w in str(text or "").lower().split()
            if w.strip(string.punctuation + "।")]


def _same(word, token):
    """The word as the token, or as its plural or singular."""
    return token == word or token == word + "s" or word == token + "s"


def find(words, mails):
    """The indexes (in screen order) of the shown mails that match the words: every significant word appears in the
    sender or the subject. When none does and the words name a group ("bank", "bills"), the mails in that group.
    [] when nothing matches."""
    significant = [w for w in _tokens(words) if w not in _STOP]
    if significant:
        hits = []
        for index, row in enumerate(mails):
            tokens = _tokens(f"{row.get('sender') or ''} {row.get('subject') or ''}")
            if all(any(_same(word, token) for token in tokens) for word in significant):
                hits.append(index)
        if hits:
            return hits
    group = mail_groups._group_of(" ".join(_tokens(words)))
    if group is not None:
        return [index for index, row in enumerate(mails) if mail_groups.classify(row) == group]
    return []


def which(hindi=False):
    return LINES["which"][1 if hindi else 0]


def no_more(hindi=False):
    return LINES["no_more"][1 if hindi else 0]


def check_first(hindi=False):
    """The sentence for a mail action that names a mail when no mail is on the screen."""
    return LINES["check_first"][1 if hindi else 0]


def names_mail_action(text):
    """True when the words are an action (archive, trash, read, skip) that names a mail: "इस मेल को डिलीट कर दो",
    "delete this mail". A bare verb does not; neither does a question, a negation or a reminder or task."""
    asked = request(text)
    return bool(asked and asked[0] == "action" and _MAIL_WORD.search(mail_groups._clean(text)))


def protected(hindi=False):
    return LINES["protected"][1 if hindi else 0]


def only(count, hindi=False):
    if hindi:
        return f"स्क्रीन पर सिर्फ़ {count} हैं।"
    return f"There are only {count} on the screen."


def ask(action, sender, hindi=False):
    """The yes or no before an action on one mail, naming its sender."""
    english, hindi_text = _ASK[action]
    return (hindi_text if hindi else english).format(sender=sender)
