"""Talk pads with pictures (AAC): a main board and a board per topic, in English ("Talk") and Dutch ("Praten").
Each cell shows a Mulberry symbol (all 3436 of its English set in unhindered/symbols/mulberry-en.zip, read when shown;
CC BY-SA 4.0, Steve Lee: see NOTICE) with its phrase under it;
picking it says the phrase with the read-aloud voice, a topic cell opens that topic's board. The boards are built-in
pads (pads.BUILTIN): they can be changed and reset like the others."""
from pathlib import Path

SYMBOLS = Path(__file__).resolve().parent / "symbols" / "mulberry-en.zip"
SYMBOL = "symbol:"                              # a cell's icon "symbol:<name>" = SYMBOLS/<name>.svg

# the main board's name per language, and each topic: key -> (English name, Dutch name)
MAIN = {"en": "Talk", "nl": "Praten"}
TOPICS = {"feel": ("Talk: feelings", "Praten: gevoel"), "care": ("Talk: body and care", "Praten: lichaam en zorg"),
          "food": ("Talk: food and drink", "Praten: eten en drinken"), "do": ("Talk: things to do", "Praten: dingen doen"),
          "people": ("Talk: people and chat", "Praten: mensen en kletsen"), "ask": ("Talk: questions", "Praten: vragen")}

# board -> (columns, rows, cells); a cell: (symbol, English, Dutch) says the words; (symbol, "->topic") opens a board
# ("->main" the main board); (symbol, "close") closes the pad; a symbol "" = words only (no picture for it)
BOARDS = {
    "main": (4, 4, [
        ("correct", "Yes", "Ja"), ("mistake_no_wrong", "No", "Nee"), ("more", "More, please", "Meer, alsjeblieft"),
        ("finish", "I am finished", "Ik ben klaar"),
        ("help_,_to", "Can you help me, please?", "Kun je me even helpen?"), ("wait_,_to", "Wait, please", "Wacht even"),
        ("want_,_to", "I want that", "Dat wil ik"), ("hello", "Hello", "Hallo"),
        ("happy_man", "->feel"), ("need_toilet", "->care"), ("drink", "->food"), ("play_,_to", "->do"),
        ("family", "->people"), ("what", "->ask"), ("computer_1", "->Keyboard"), ("close_,_to", "close")]),
    "feel": (4, 4, [
        ("happy_man", "I am happy", "Ik ben blij"), ("sad_man", "I am sad", "Ik ben verdrietig"),
        ("angry_man", "I am angry", "Ik ben boos"), ("afraid_man", "I am scared", "Ik ben bang"),
        ("sleep_male_,_to", "I am tired", "Ik ben moe"), ("thumbs", "I am OK", "Het gaat goed"),
        ("good", "I like it", "Dat vind ik fijn"), ("bad", "I don't like it", "Dat vind ik niet fijn"),
        ("headache", "I have a headache", "Ik heb hoofdpijn"), ("back_ache", "Something hurts", "Ik heb ergens pijn"),
        ("hot", "I am too hot", "Ik heb het te warm"), ("warm_clothes", "I am cold", "Ik heb het koud"),
        ("laughing_man", "That's funny", "Dat is grappig"), ("hug_,_to", "I would like a hug", "Ik wil graag een knuffel"),
        ("happy_man", "->main"), ("close_,_to", "close")]),
    "care": (4, 4, [
        ("need_toilet", "I need the toilet", "Ik moet naar de wc"), ("thirsty", "I am thirsty", "Ik heb dorst"),
        ("hungry", "I am hungry", "Ik heb honger"), ("medicine", "I need my medicine", "Ik heb mijn medicijnen nodig"),
        ("glasses", "My glasses, please", "Mijn bril, alsjeblieft"), ("clean_hands", "I want to wash", "Ik wil me wassen"),
        ("shower", "I want a shower", "Ik wil douchen"), ("get_dressed_,_to", "Help me get dressed, please",
                                                               "Help me met aankleden, alsjeblieft"),
        ("bed_time", "I want to sleep", "Ik wil slapen"), ("sit_,_to", "Please change my position",
                                                           "Wil je me anders neerzetten?"),
        ("blanket", "A blanket, please", "Een deken, alsjeblieft"), ("turn_off_light_switch_,_to",
                                                                    "Turn the light off, please", "Wil je het licht uitdoen?"),
        ("wheelchair", "My wheelchair, please", "Mijn rolstoel, alsjeblieft"), ("doctor_1a", "I need a doctor",
                                                                               "Ik heb een dokter nodig"),
        ("happy_man", "->main"), ("close_,_to", "close")]),
    "food": (4, 4, [
        ("water", "Water, please", "Water, alsjeblieft"), ("tea", "Tea, please", "Thee, alsjeblieft"),
        ("coffee", "Coffee, please", "Koffie, alsjeblieft"), ("milk", "Milk, please", "Melk, alsjeblieft"),
        ("apple_juice", "Juice, please", "Sap, alsjeblieft"), ("sandwich", "A sandwich, please", "Een boterham, alsjeblieft"),
        ("fruit", "Some fruit, please", "Wat fruit, alsjeblieft"), ("biscuits", "A biscuit, please", "Een koekje, alsjeblieft"),
        ("chocolate", "Some chocolate, please", "Wat chocola, alsjeblieft"), ("dinner_hot", "Something warm to eat, please",
                                                                             "Iets warms om te eten, alsjeblieft"),
        ("straw", "A straw, please", "Een rietje, alsjeblieft"), ("spoon", "A spoon, please", "Een lepel, alsjeblieft"),
        ("more", "More, please", "Meer, alsjeblieft"), ("finish", "I have had enough", "Ik heb genoeg gehad"),
        ("happy_man", "->main"), ("close_,_to", "close")]),
    "do": (4, 3, [
        ("switch_on_television_,_to", "Turn on the TV, please", "Wil je de tv aanzetten?"),
        ("music", "Put on some music, please", "Wil je muziek opzetten?"),
        ("computer_1", "I want to use the computer", "Ik wil de computer gebruiken"),
        ("telephone_handset", "I want to call someone", "Ik wil iemand bellen"),
        ("go_outside_,_to", "I want to go outside", "Ik wil naar buiten"), ("walk_,_to", "Let's go for a walk",
                                                                        "Zullen we gaan wandelen?"),
        ("play_,_to", "Let's play a game", "Zullen we een spelletje doen?"), ("book_shelf", "Read to me, please",
                                                                            "Wil je me voorlezen?"),
        ("car", "Let's go by car", "Zullen we met de auto gaan?"), ("sit_in_beanbag_,_to", "I want to rest",
                                                                    "Ik wil even rusten"),
        ("happy_man", "->main"), ("close_,_to", "close")]),
    "people": (4, 3, [
        ("hello", "Hello", "Hallo"), ("", "Goodbye", "Doei"), ("", "Thank you", "Dank je wel"),
        ("", "Please", "Alsjeblieft"),
        ("mum_parent", "I want my mum", "Ik wil mijn moeder"), ("dad_parent", "I want my dad", "Ik wil mijn vader"),
        ("family", "I want to see my family", "Ik wil mijn familie zien"), ("nurse_1a", "Can you call the nurse?",
                                                                           "Wil je de verpleging roepen?"),
        ("", "Sorry", "Sorry"), ("", "How are you?", "Hoe gaat het met jou?"),
        ("happy_man", "->main"), ("close_,_to", "close")]),
    "ask": (4, 3, [
        ("what", "What is that?", "Wat is dat?"), ("where", "Where are we going?", "Waar gaan we heen?"),
        ("who", "Who is that?", "Wie is dat?"), ("when", "When?", "Wanneer?"), ("why", "Why?", "Waarom?"),
        ("how", "How does it work?", "Hoe werkt het?"), ("how_many", "How many?", "Hoeveel?"),
        ("think_,_to", "Let me think", "Even nadenken"), ("correct", "That's right", "Dat klopt"),
        ("mistake_no_wrong", "That's not right", "Dat klopt niet"),
        ("happy_man", "->main"), ("close_,_to", "close")]),
}
BACK = "happy_man"                              # (the main board's own symbol is drawn for "back")


_ZIP = []                                       # (the open symbol archive, once)


def _zip():
    if not _ZIP:
        import zipfile
        try:
            _ZIP.append(zipfile.ZipFile(SYMBOLS))
        except (OSError, zipfile.BadZipFile):
            _ZIP.append(None)
    return _ZIP[0]


def all_symbols():
    """Every symbol's name, A to Z."""
    z = _zip()
    return sorted(n[:-4] for n in z.namelist() if n.endswith(".svg")) if z is not None else []


def symbol_data(icon):
    """A cell's icon "symbol:<name>" -> the symbol's SVG (bytes), or None when it is not a symbol or not there."""
    z = _zip()
    if not str(icon).startswith(SYMBOL) or z is None:
        return None
    try:
        return z.read(str(icon)[len(SYMBOL):] + ".svg")
    except KeyError:
        return None


def title(name):
    """A symbol's name as words: "want_,_to" -> "want (to)", "doctor_1a" -> "doctor"."""
    import re
    words = name.replace("_,_", " (").replace("_", " ")
    words = re.sub(r" \d+[a-z]?$", "", words)
    return words + ")" if "(" in words else words


def names():
    """Every symbol the boards use (what tools/get_symbols.py downloads)."""
    return sorted({c[0] for _, _, cells in BOARDS.values() for c in cells if c[0]})


def board_name(key, lang):
    return MAIN[lang] if key == "main" else TOPICS[key][0 if lang == "en" else 1]


def pads():
    """{pad name: pad} for both languages."""
    out = {}
    for lang in MAIN:
        for key, (cols, rows, cells) in BOARDS.items():
            made = []
            for c in cells:
                icon = SYMBOL + c[0] if c[0] else ""
                if c[1] == "close":
                    made.append({"label": "", "icon": icon, "options": ["close"]})
                elif c[1].startswith("->"):
                    to = c[1][2:]
                    target = "Keyboard" if to == "Keyboard" else board_name(to, lang)
                    made.append({"label": "", "icon": icon if to != "main" else SYMBOL + BACK,
                                 "options": ["pad:" + target]})
                else:
                    made.append({"label": "", "icon": icon, "options": ["say:" + (c[1] if lang == "en" else c[2])]})
            name = board_name(key, lang)
            out[name] = {"name": name, "cols": cols, "rows": rows, "select": ["Brows_Up"], "lang": lang,
                         "full": True, "cells": made}          # (big targets: the whole screen, can be changed)
    return out
