"""Choice lists that show in more than one place, so the same question always has the same answers, in the same words
and order. [(value, English text)]; shown() translates them."""
from ..i18n import tr

LANGUAGE_NAMES = [("nl", "Dutch"), ("en", "English")]
# word suggestions: in any program, on a pad, in one cell of a pad
TYPING_LANGUAGES = [("auto", "automatic: the language you type"), ("", "the app's language")] + LANGUAGE_NAMES + [
    ("both", "Dutch and English together")]
PAD_LANGUAGES = TYPING_LANGUAGES + [("off", "off")]
CELL_LANGUAGES = [("", "the pad's language"), TYPING_LANGUAGES[0]] + TYPING_LANGUAGES[2:]
# the voice for a phrase, a selection ...
SPEECH_LANGUAGES = [("", "guessed from the words")] + LANGUAGE_NAMES
# what dictation listens for
DICTATION_LANGUAGES = [("", "Dutch or English, as heard")] + LANGUAGE_NAMES


def az(text):
    """The sort key for lists shown from A to Z: capitals and accents do not matter, numbers count as numbers ("Marker
    2" before "Marker 10")."""
    import re
    import unicodedata
    text = "".join(c for c in unicodedata.normalize("NFKD", str(text)) if not unicodedata.combining(c)).casefold()
    return [(0, int(p), "") if p.isdigit() else (1, 0, p) for p in re.split(r"(\d+)", text) if p]


def shown(choices):
    return [(v, tr(text)) for v, text in choices]


def fill(box, choices, current=None):
    """The choices in a dropdown, the current one picked (one not in the list: the first)."""
    for v, text in shown(choices):
        box.addItem(text, v)
    box.setCurrentIndex(max(box.findData(current), 0))
    return box
