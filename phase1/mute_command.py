"""
Mute by voice: a whole sentence such as "mute yourself" or "go on mute" mutes Friday (server.py, handle). The fixed
line is spoken first and then the HUD's Mute button state is set; no model is called. Unmuting stays the HUD button.
The picker (intent.py) may also choose mute_microphone for a request no fixed phrase matches.
"""

import re

import wake

LINE_EN = "Muted. Use the Mute button to unmute me."
LINE_HI = "म्यूट हो गई। मुझे अनम्यूट करने के लिए म्यूट बटन दबाइए।"

# The whole cleaned sentence -> True when the reply is Hindi. Only these match; "how do I mute yourself in Teams" does not.
PHRASES = {
    "mute": False,
    "stop": True,
    "mute yourself": True,
    "go on mute": False,
    "mute karo": True,
    "mute ho jao": True,
    "mute kar do": True,
    "म्यूट हो जाओ": True,
    "म्यूट करो": True,
    "म्यूट कर दो": True,
    "अपने आप को म्यूट करो": True,
    "अपने आप को म्यूट कर लो": True,
    "अपने आप को mute करो": True,
    "apne aap ko mute karo": True,
    "mute हो जाओ": True,
    "म्यूट हो जा": True,
    "आप म्यूट हो जाओ": True,
    "apna mic band karo": True,
    "mic band kar do": True,
    "sunna band karo": True,
    "अपना माइक बंद करो": True,
    "सुनना बंद करो": True,
}


def phrase(text):
    """True or False (the reply is Hindi) when the whole sentence is a mute phrase, with or without the wake name;
    None otherwise."""
    core = wake.strip_name(text or "").lower().replace("\u2019", "'")
    core = " ".join(re.sub(r"[^a-z' \u0900-\u0963\u0966-\u097F]", " ", core).split())
    return PHRASES.get(core)


def reply(hindi):
    """The one short line said before the microphone is muted."""
    return LINE_HI if hindi else LINE_EN
