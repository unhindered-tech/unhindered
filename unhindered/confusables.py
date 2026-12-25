"""Mix-ups: words that sound (almost) the same but are written differently, so a spelling checker passes them
(their / there, wordt / word). For each found word: the others it may have been meant as, each with a short
explanation. A hand-checked list of common ones per language, not grammar checking: the word is shown with its
alternatives, the person decides."""
import re

GROUPS = {
    "en": [
        [("their", "belongs to them: their house"), ("there", "a place, or 'there is': over there"),
         ("they're", "they are: they're late")],
        [("your", "belongs to you: your bag"), ("you're", "you are: you're right")],
        [("its", "belongs to it: the dog wags its tail"), ("it's", "it is / it has: it's raining")],
        [("to", "towards, or before a verb: go to school, to read"), ("too", "also, or more than enough: too hot"),
         ("two", "the number 2")],
        [("then", "after that, at that time"), ("than", "when comparing: bigger than")],
        [("affect", "a verb, to change something: it affects me"), ("effect", "a noun, the result: a big effect")],
        [("accept", "to take or agree: accept a gift"), ("except", "but not: all except one")],
        [("lose", "to not win, or to not have any more: lose a game"), ("loose", "not tight: a loose shoe")],
        [("whose", "belongs to whom: whose coat is this?"), ("who's", "who is / who has: who's there?")],
        [("weather", "rain, sun, wind"), ("whether", "if: whether or not")],
        [("were", "past of 'are': they were here"), ("where", "which place: where is it?"),
         ("we're", "we are: we're ready")],
        [("hear", "with your ears"), ("here", "this place")],
        [("know", "to have learned: I know"), ("no", "not yes")],
        [("new", "not old"), ("knew", "past of know: I knew it")],
        [("write", "with a pen or keyboard"), ("right", "correct, or not left")],
        [("buy", "to pay for"), ("by", "next to, or done by"), ("bye", "goodbye")],
        [("brake", "to slow down: the car's brake"), ("break", "to make something go to pieces, or a pause")],
        [("piece", "a part: a piece of cake"), ("peace", "no war, quiet")],
        [("quite", "fairly, very: quite good"), ("quiet", "not loud")],
        [("advice", "a noun: good advice"), ("advise", "a verb: I advise you")],
        [("principal", "the head of a school, or main"), ("principle", "a rule or belief")],
        [("passed", "past of pass: she passed the test"), ("past", "earlier times, or beyond: walk past")],
        [("which", "what one: which one?"), ("witch", "a woman doing magic")],
        [("meet", "to come together"), ("meat", "food from animals")],
        [("week", "seven days"), ("weak", "not strong")],
        [("see", "with your eyes"), ("sea", "a lot of salt water")],
        [("one", "the number 1"), ("won", "past of win")],
        [("for", "meant for someone or something"), ("four", "the number 4")],
        [("through", "in one side and out the other"), ("threw", "past of throw")],
        [("allowed", "permitted"), ("aloud", "so others can hear: read aloud")],
        [("whole", "all of it"), ("hole", "an opening")],
        [("board", "a flat piece of wood, or to get on"), ("bored", "with nothing interesting to do")],
    ],
    "nl": [
        [("word", "ik word, word jij (vraag, jij achter het werkwoord)"),
         ("wordt", "hij / zij / het wordt, jij wordt")],
        [("vind", "ik vind, vind jij"), ("vindt", "hij / zij / het vindt, jij vindt")],
        [("gebeurt", "nu: het gebeurt (hij / zij / het: stam + t)"),
         ("gebeurd", "voltooid: het is gebeurd ('t kofschip: geen t, dus d)")],
        [("antwoord", "ik antwoord, of: het antwoord"), ("antwoordt", "hij / zij / het antwoordt, jij antwoordt")],
        [("zei", "verleden tijd van zeggen: hij zei"), ("zij", "die vrouw, of die mensen: zij komt")],
        [("wij", "ik en anderen: wij gaan"), ("wei", "een grasveld met koeien")],
        [("leiden", "de weg wijzen, of een team leiden"), ("lijden", "pijn of verdriet hebben")],
        [("reist", "hij reist: op reis gaan"), ("rijst", "het eten, of: het deeg rijst")],
        [("hart", "het orgaan, of het midden: het hart van de stad"), ("hard", "niet zacht, of snel: hard rijden")],
        [("peil", "een niveau: het waterpeil"), ("pijl", "het ding van pijl en boog, of een richtingteken")],
        [("rauw", "niet gekookt"), ("rouw", "verdriet om iemand die gestorven is")],
        [("hij", "die man of jongen"), ("hei", "de heide, of een paal de grond in slaan")],
        [("eis", "wat je vraagt of verlangt"), ("ijs", "bevroren water, of een ijsje")],
        [("houd", "ik houd, houd jij"), ("houdt", "hij / zij / het houdt, jij houdt")],
        [("rond", "niet hoekig, of: rond de tafel"), ("rondt", "hij / zij / het rondt af")],
    ],
}

# very common words that are nearly always meant: offered as the alternative, not pointed out themselves (else
# almost every sentence would be full of marks)
QUIET = {"en": {"to", "for", "one", "by", "no", "see", "right", "new", "here", "which", "know", "past"},
         "nl": {"hij", "wij", "zij", "rond"}}
_INDEX = {lang: {w: g for g in groups for w, _ in g} for lang, groups in GROUPS.items()}
WORD = re.compile(r"[A-Za-zÀ-ÿ']+")


def alternatives(word, lang):
    """The other words of word's mix-up group as [(word, explanation)] (empty: not a known mix-up); the found word's
    own explanation first as (word, explanation)."""
    group = _INDEX.get(lang, {}).get(word.lower())
    if group is None:
        return None, []
    own = next(x for x in group if x[0] == word.lower())
    return own, [x for x in group if x[0] != word.lower()]


def find(text, lang):
    """Every word in text that is a known mix-up: [(start, end, word, own explanation, [(other, explanation)])]."""
    out = []
    for m in WORD.finditer(text):
        if m.group().lower() in QUIET.get(lang, ()):
            continue
        own, others = alternatives(m.group(), lang)
        if others:
            out.append((m.start(), m.end(), m.group(), own[1], others))
    return out


def replace(text, start, end, new):
    """text with the word at start..end replaced by new, keeping a capital at its start."""
    old = text[start:end]
    if old[:1].isupper():
        new = new[:1].upper() + new[1:]
    return text[:start] + new + text[end:]
