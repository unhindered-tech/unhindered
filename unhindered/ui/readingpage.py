"""Reading & writing page: read aloud (speech.py), the support with the strongest evidence for readers with dyslexia:
a voice per language (Dutch and English; the language is told apart per text), the speed,
a field to try it, the binding that reads the selected text aloud; and dictation (dictation.py): speak, and the words
are written into the program you are in."""
from PySide6.QtWidgets import QComboBox, QLineEdit, QPlainTextEdit, QPushButton, QVBoxLayout, QWidget

from .. import dictation, speech
from ..bindings import binding
from ..i18n import current, tr
from .bindingspage import binding_rows
from .choices import DICTATION_LANGUAGES, LANGUAGE_NAMES, TYPING_LANGUAGES, fill, shown
from .widgets import FlowLayout, Page, Switch, button, check, combo, label, number, slider



OCR_ENGINES = [("paddle", "PaddleOCR (recommended)"), ("tesseract", "Tesseract")]

class ReadingPage(Page):
    def __init__(self, store, app=None):
        super().__init__("Reading & writing", "Read aloud: select text in any program and use your gesture or voice command; the "
                         "app reads it with an offline voice (nothing leaves this computer). Dutch and English are "
                         "told apart per text.")
        self.store, self.app = store, app
        self._card_voices()
        self._card_suggest()
        self._card_programs()
        self._card_try()
        self._card_bindings()
        self._card_dictation()
        self._card_screen()
        self._card_braille()

    def _card_voices(self):
        s = self.store
        c = self.card("Voices")
        have = speech.installed()
        if not have:
            c.wide(label(tr("No voices installed (models/voices): run install-dev.sh, or reinstall the app."),
                         None, wrap=True))
        for lang, name in LANGUAGE_NAMES:
            box = QComboBox()
            box.addItem(tr("automatic"), "")
            for v in speech.VOICES[lang]:
                if v in have:
                    box.addItem(speech.VOICE_NAMES[v], v)
            box.setCurrentIndex(max(box.findData(speech.current_name(s.get("read_voice_" + lang))), 0))
            box.currentIndexChanged.connect(lambda _, b=box, k="read_voice_" + lang: s.set(k, b.currentData()))
            c.add(tr(name), box)
        slider(s, c, "read_speed", "Speed", 0.5, 2.0, 0.05, "×", "1 = normal; lower = slower and clearer")
        combo(s, c, "echo_typing", "Say what I type", [("off", tr("off")), ("words", tr("each word")),
                                                        ("letters", tr("each letter and word")),
                                                        ("chars", tr("each letter"))],
              "in any program: hearing a word helps to notice a wrong one; uses the desktop's accessibility interface "
              "(as a screen reader does). Nothing is stored")
        hl = check(s, c, "read_highlight", "Highlight the sentence being read",
              "reading from the text cursor: the sentence you hear is marked on the screen (in the reading ruler's "
              "colour); the text itself is not changed or selected")
        from .widgets import lab_rows
        lab_rows(s, c, hl)
        check(s, c, "read_mixed", "Switch voice for sentences in the other language",
              "an English sentence in a Dutch text is read by the English voice (and the other way round); one "
              "foreign word in a sentence does not switch it")
        check(s, c, "read_spell_odd", "Spell what is not a word",
              "typing mistakes, codes and abbreviations such as asdfgh, AB12CD or KLM letter by letter (a voice would "
              "otherwise say them as a made-up word); addresses with 'at' and 'dot'")


    def _card_suggest(self):
        """Word suggestions in any program (ui/suggest.py): language, where the strip shows, its size, how many, and
        what picks a suggestion (bindings: any gesture, sound, word, key or switch; or chosen with the head)."""
        s = self.store
        c = self.suggest_card = self.card("Word suggestions")
        check(s, c, "predict_anywhere", "Word suggestions while I type, in any program",
              "a strip with words that start with what you typed (and spelling corrections); click one, or pick it "
              "with what you set below, to type the rest of it")
        check(s, c, "predict_skip_fullscreen", "Not in full-screen programs",
              "games, videos and presentations that fill the screen")
        check(s, c, "predict_skip_games", "Not in Games mode", "")
        never = QLineEdit(str(s.get("predict_skip") or ""))
        never.setPlaceholderText(tr("program names, comma separated; * matches anything"))
        never.editingFinished.connect(lambda: s.set("predict_skip", never.text().strip()))
        s.changed.connect(lambda k: never.setText(str(s.get("predict_skip") or ""))
                          if k in ("predict_skip", "*") and not never.hasFocus() else None)
        c.add(tr("Never in"), never, None, tr("steam_app_* = games started through Steam, *.exe = Windows programs "
                                             "run through Wine; the ✕ on the suggestions adds the program you type in"))
        combo(s, c, "predict_anywhere_lang", "Suggestions in", shown(TYPING_LANGUAGES),
              "automatic: from the last words you typed and the word you are typing; Dutch and English words are "
              "ranked together until that is clear")
        check(s, c, "predict_next", "Suggest the next word",
              "right after a space: the words that usually come next (\"thank\" → you); the word before also helps "
              "rank what you start typing")
        check(s, c, "predict_autocorrect", "Correct misspelled words as I type",
              "when you finish a word with a space or punctuation and it is clearly misspelled (\"teh\", \"dont\", "
              "\"omdta\"), it is replaced, as a phone keyboard does; Backspace right after puts back what you typed "
              "(and that word is left alone after). Real words, names and your own words are never changed. Only in "
              "programs that tell what is typed")
        check(s, c, "predict_learn", "Learn my own words",
              "names and words you use, typed at least twice, are suggested too, and words you often use rank higher. "
              "Kept only on this computer, never sent. Learned only in programs that tell what is typed (browsers, "
              "office programs, editors), never in password fields, terminals or programs that do not")
        mine = button(tr("My words…"))
        mine.clicked.connect(self._my_words)
        c.add("", mine, None, tr("see what was learned, remove words or forget them all"))
        combo(s, c, "suggest_place", "Show them", [("cursor", tr("under the text cursor")),
                                                   ("bottom", tr("at the bottom of the screen")),
                                                   ("top", tr("at the top of the screen")),
                                                   ("mine", tr("where I dragged them"))],
              "drag them by their ⠿ handle to put them anywhere; a program that does not say where its text cursor "
              "is gets them at the bottom")
        combo(s, c, "suggest_size", "Text size", [(1.0, tr("normal")), (1.25, tr("larger")), (1.5, tr("large")),
                                                  (2.0, tr("very large"))], kind=float)
        combo(s, c, "suggest_count", "How many", [(n, str(n)) for n in (3, 4, 5, 6, 8)], kind=int)
        check(s, c, "suggest_hints", "Show what picks each suggestion",
              "the gesture, key or switch set below, in small letters under each word")
        check(s, c, "suggest_head", "Choose with the head",
              "while suggestions show, one is lit: turn your head right or left to light the next or the one before "
              "(the pointer holds still meanwhile); pick it with what you set for \"the lit suggestion\" below")
        number(s, c, "suggest_head_deg", "Head turn per suggestion", 0.1, 9999, "°", "any number of degrees: a small "
               "one needs little movement but is harder to hold still on one word", decimals=1)
        self.pick_buttons = []
        for keys in [str(k) for k in range(1, 6)] + ["lit"]:     # what picks: a binding, so anything can
            b = button("")
            b.clicked.connect(lambda _=False, k=keys: self._pick_edit(k))
            name = tr("Pick the lit suggestion with") if keys == "lit" else tr("Pick suggestion %d with") % int(keys)
            b.setProperty("rowlabel", name)
            c.add(name, b, help_text=tr(
                "a gesture, sound, word, key or switch (a key is taken from other programs only while suggestions "
                "show)") if keys == "1" else "")
            self.pick_buttons.append((keys, b))
        self._pick_fill()

    def _my_words(self):
        from .mywords import MyWords
        app = self.app
        mine = app._mine() if app is not None else None
        if mine is None:                        # (switched off: what was learned before can still be removed)
            from ..system import config_dir
            from ..wordpredict import Personal
            from .appshared import MY_WORDS
            mine = Personal(config_dir() / MY_WORDS)
        MyWords(mine, self).exec()

    def _pick_bindings(self, keys):
        return [i for i, b in enumerate(self.store.get("bindings"))
                if b["action"] == "pick_suggestion" and b.get("keys", "") == keys]

    def _pick_fill(self):
        from ..bindings import describe
        bs = self.store.get("bindings")
        for keys, b in self.pick_buttons:
            found = [describe(bs[i]["trigger"]) + ("" if bs[i].get("enabled", True) else " (%s)" % tr("off"))
                     for i in self._pick_bindings(keys)]
            b.setText(" / ".join(found) + "  " + tr("Change…") if found else tr("Not set: set up…"))
            b.setAccessibleName("%s: %s" % (b.property("rowlabel"), b.text()))   # (what it shows, not only its row)

    def _pick_edit(self, k):
        """The binding editor for "Pick suggestion k" (keys "1".."5", "lit"): the existing one, or a new one with Record started (do the
        gesture, say the word or press the key now)."""
        from PySide6.QtCore import QTimer
        from PySide6.QtWidgets import QDialog
        from ..bindings import MODES
        from .bindingedit import BindingEditor
        bs = list(self.store.get("bindings"))
        have = self._pick_bindings(k)
        b = bs[have[0]] if have else binding("Mouth_Open", "pick_suggestion", k, modes=list(MODES))
        d = BindingEditor(self, b, self.store.cfg, getattr(self.app, "runner", None), not have)
        if not have:
            QTimer.singleShot(0, d._detect)
        if d.exec() != QDialog.Accepted:
            return
        if have and d.removed:
            del bs[have[0]]
        elif have:
            bs[have[0]] = d.result_binding()
        else:
            bs.append(d.result_binding())
        self.store.set("bindings", bs)
        self._pick_fill()

    def showEvent(self, e):
        super().showEvent(e)
        if hasattr(self, "pick_buttons"):
            self._pick_fill()                   # (bindings may have changed on another page)

    def _card_programs(self):
        """Chromium-based browsers and Electron programs (VS Code ...) show their text to the accessibility interface
        only when started with a flag (takepart.py): without it, word suggestions and typing echo follow the keyboard
        (keytyping.py: suggestions docked at the bottom), and reading from the cursor sees nothing in them."""
        from ..system import PLATFORM
        if PLATFORM != "linux":
            return
        c = self.programs_card = self.card(
            "Browsers and code editors",
            "Word suggestions and saying what you type work in every program. Programs that also show their text to "
            "the desktop's accessibility interface get the suggestions right under the text cursor (others: at the "
            "bottom of the screen), and only there can reading start from the text cursor. Firefox and most programs "
            "do that; Chromium, Chrome, Edge, Brave and programs such as VS Code, Discord and Slack only when started "
            "in a special way. This adds that to their menu entry (in your own applications folder; Undo takes it "
            "out). It works from the program's next start.")
        self.programs_box = QWidget()
        self.programs_box.setProperty("searchless", True)     # (one row per installed program: not settings)
        self.programs_rows = QVBoxLayout(self.programs_box)
        self.programs_rows.setContentsMargins(0, 0, 0, 0)
        c.wide(self.programs_box)
        self.programs_note = c.wide(label("", "help", wrap=True))
        self._programs_fill()

    def _programs_fill(self):
        from .. import takepart
        while self.programs_rows.count():
            w = self.programs_rows.takeAt(0).widget()
            if w is not None:
                w.hide()                        # (at once: deleteLater leaves it visible to Tab until the next turn)
                w.deleteLater()
        apps = takepart.candidates()
        if not apps:
            self.programs_rows.addWidget(label("None of these programs is installed.", "faint", wrap=True))
        for a in apps:
            row = QWidget()
            h = FlowLayout(row)
            h.setContentsMargins(0, 0, 0, 0)
            h.addWidget(label(a["name"], None))
            state = (tr("ready") if a["ours"] else tr("ready (set up by you)")) if a["ready"] else tr("not yet")
            h.addWidget(label(state, "faint"))
            if not a["ready"]:
                b = button(tr("Make it take part"))
                b.clicked.connect(lambda _=False, a=a: self._programs_do(a, True))
                b.setAccessibleName(tr("Make it take part: %s") % a["name"])
                h.addWidget(b)
            elif a["ours"]:
                b = button(tr("Undo"))
                b.clicked.connect(lambda _=False, a=a: self._programs_do(a, False))
                b.setAccessibleName(tr("Undo: %s") % a["name"])
                h.addWidget(b)
            self.programs_rows.addWidget(row)

    def _programs_do(self, app_entry, on):
        from .. import takepart
        try:
            (takepart.prepare if on else takepart.undo)(app_entry)
        except OSError as e:
            self.programs_note.setText(tr("Could not change the menu entry: %s") % e)
            return
        self._programs_fill()
        open_now = takepart.running([app_entry]) if on else []
        self.programs_note.setText(
            tr("%s is open now: close it completely and start it again from the menu.") % ", ".join(open_now)
            if open_now else tr("Done. Start it from the menu (or the panel) as usual."))

    def _card_try(self):
        c = self.card("Try it")
        self.text = QPlainTextEdit()
        self.text.setAccessibleName(tr("Text to read"))
        self.text.setPlaceholderText(tr("Type or paste a text here, then press Read."))
        self.text.setMinimumHeight(110)
        c.wide(self.text)
        self.with_box = QComboBox()             # a language, or one voice to hear how it sounds
        self.with_box.addItem(tr("automatic: the voice of the language the text is in"), ("", ""))
        have = speech.installed()
        for lang, name in LANGUAGE_NAMES:
            if any(v in have for v in speech.VOICES[lang]):
                self.with_box.addItem(tr("%s: the voice set above") % tr(name), (lang, ""))
        for lang, _ in LANGUAGE_NAMES:
            for v in speech.VOICES[lang]:
                if v in have:
                    self.with_box.addItem(speech.VOICE_NAMES[v], (lang, v))
        c.add(tr("Read it with"), self.with_box, None, tr("a language, or one voice to hear how it sounds. Without a "
                                                          "text above, Read says an example sentence"))
        self.read_b, self.stop_b = QPushButton(tr("Read")), QPushButton(tr("Stop"))
        self.spell_b = QPushButton(tr("Spell"))
        self.spell_b.setToolTip(tr("letter by letter"))
        self.spell_b.clicked.connect(lambda: self._try(spell=True))
        self.read_b.setObjectName("primary")
        self.read_b.clicked.connect(lambda: self._try())
        self.stop_b.clicked.connect(lambda: self.app and self.app.stop_reading())
        self.save_b = QPushButton(tr("Save as audio…"))
        self.save_b.setToolTip(tr("the text spoken into a sound file (WAV), to listen to later or on a phone"))
        self.save_b.clicked.connect(lambda: self.app and self.app.save_audio(
            self.text.toPlainText(), lang=self.with_box.currentData()[0] or None,
            voice=self.with_box.currentData()[1] or None))
        self.mixups_b = QPushButton(tr("Check mix-ups"))
        self.mixups_b.setToolTip(tr("words that sound alike but are written differently (their / there, wordt / "
                                    "word): each with what the others mean; a click puts another in its place"))
        self.mixups_b.clicked.connect(self.check_mixups)
        row = QWidget()
        h = FlowLayout(row)
        h.setContentsMargins(0, 0, 0, 0)
        h.addWidget(self.read_b)
        h.addWidget(self.spell_b)
        h.addWidget(self.stop_b)
        h.addWidget(self.save_b)
        h.addWidget(self.mixups_b)
        h.addStretch(1)
        c.wide(row)
        self.state = c.wide(label("", None, wrap=True))
        self.mixups = QWidget()
        self.mixups_lay = QVBoxLayout(self.mixups)
        self.mixups_lay.setContentsMargins(0, 0, 0, 0)
        c.wide(self.mixups)

    def _try(self, spell=False):
        """Read what is in the field (nothing there: an example sentence) with the chosen language or voice."""
        lang, voice = self.with_box.currentData()
        text = self.text.toPlainText()
        if not text.strip() and not spell:
            text = speech.SAMPLES[lang or ("nl" if current() == "nl" else "en")]
        if self.app and text.strip():
            self.app.read_aloud(text, spell=spell, lang=lang or None, voice=voice or None)

    def check_mixups(self):
        """List the words in the text that are often mixed up (confusables.py), each with its alternatives as buttons
        that put that word in its place."""
        from .. import confusables, speech
        while self.mixups_lay.count():
            w = self.mixups_lay.takeAt(0).widget()
            if w:
                w.hide()
                w.deleteLater()
        text = self.text.toPlainText()
        lang = speech.guess_language(text, "nl" if current() == "nl" else "en")
        found = confusables.find(text, lang)
        if not found:
            self.mixups_lay.addWidget(label(tr("No common mix-ups found."), "faint"))
            return
        seen = set()
        for start, end, word, own, others in found:
            if (word.lower(), start) in seen:
                continue
            seen.add((word.lower(), start))
            row = QWidget()
            h = FlowLayout(row)
            h.addWidget(label(tr("“%s”: %s. Or:") % (word, own)))
            for other, meaning in others:
                b = QPushButton("%s (%s)" % (other, meaning))
                b.setAccessibleName(b.text())  # (what it shows: a voice command can say it)
                b.setAccessibleDescription(tr("Put %s instead of %s") % (other, word))
                b.clicked.connect(lambda _=False, s0=start, e0=end, o=other: self._swap(s0, e0, o))
                h.addWidget(b)
            self.mixups_lay.addWidget(row)

    def _swap(self, start, end, new):
        from .. import confusables
        self.text.setPlainText(confusables.replace(self.text.toPlainText(), start, end, new))
        self.check_mixups()

    def _card_bindings(self):
        c = self.card("Read the selected text", "A binding with the action 'Read aloud' reads the text you selected "
                      "in any program; the same gesture again stops. Pick any gesture or a recorded word on the "
                      "Bindings page. Act sets the language: guessed from the words, or always the one you choose "
                      "(one gesture for Dutch and another for English, for example).")
        c.wide(label("Read by:", "faint"))
        actions = ("read_aloud", "read_from_cursor", "read_unit", "spell_selection", "stop_reading")
        binding_rows(c, self.store, lambda b: b["action"] in actions, binding("Kiss_x2", "read_aloud"),
                     empty=tr("No binding reads yet."))

    def _card_dictation(self):
        s = self.store
        c = self.card("Dictation", "Speak, and the words are written into the program you are in. Start with your "
                      "gesture or voice command, speak, then the same again: the text appears where you were typing. "
                      "Offline: the sound stays in memory and is dropped afterwards.")
        have = dictation.installed()
        if not have:
            c.wide(label(tr("No dictation model installed (models/asr): run install-dev.sh, or reinstall the app."),
                         None, wrap=True))
        model = QComboBox()
        model.addItem(tr("automatic"), "")
        for m, text in (("small", "accurate (Whisper small)"), ("base", "lighter, for slower computers (Whisper base)")):
            if m in have:
                model.addItem(tr(text), m)
        model.setCurrentIndex(max(model.findData(s.get("dictate_model")), 0))
        model.currentIndexChanged.connect(lambda _: s.set("dictate_model", model.currentData()))
        c.add(tr("Model"), model)
        lang = fill(QComboBox(), DICTATION_LANGUAGES, s.get("dictate_language"))
        lang.currentIndexChanged.connect(lambda _: s.set("dictate_language", lang.currentData()))
        c.add(tr("Language"), lang)
        combo(s, c, "dictate_stop_silence", "Stops", [(0.0, tr("when you give the sign again")),
                                                      (1.5, tr("after 1.5 s of silence")),
                                                      (2.5, tr("after 2.5 s of silence")),
                                                      (4.0, tr("after 4 s of silence"))],
              "by itself once you stop speaking (the sign still stops it sooner); a pause to think needs a longer "
              "time", kind=float)
        self.dictate_b = QPushButton(tr("Dictate"))
        self.dictate_b.clicked.connect(lambda: self.app and self.app.dictate())
        row = QWidget()
        h = FlowLayout(row)
        h.setContentsMargins(0, 0, 0, 0)
        h.addWidget(self.dictate_b)
        h.addStretch(1)
        c.wide(row)
        self.dictate_state = c.wide(label("", None, wrap=True))
        c.wide(label("Started / stopped by:", "faint"))
        binding_rows(c, s, lambda b: b["action"] == "dictate", binding("Smile_x2", "dictate"),
                     empty=tr("No binding starts it yet."))

    def _card_braille(self):
        """Braille on the screen (braille.py, brailleview.py): what a braille display would show."""
        from .. import braille
        from .brailleview import BrailleCells
        from .widgets import check, combo
        s = self.store
        c = self.card("Braille on the screen", "What a braille display would show, with the print text under each "
                      "cell: for helpers, teachers and learners, or trying braille without a display.")
        from .widgets import lab as _lab
        _lab(self.store, c)
        combo(s, c, "braille_table", "Braille", [(k, v[0]) for k, v in braille.TABLES.items()],
              "uncontracted: one cell per letter; contracted: with English braille's shortened words")
        combo(s, c, "braille_cells", "Cells per line", [(20, "20"), (32, "32"), (40, "40"), (80, "80")],
              "like a braille display of that size", int)
        check(s, c, "braille_show", "Show what is read aloud in braille",
              "a strip at the bottom of the screen shows the text being read aloud in braille")
        check(s, c, "braille_display", "Also on a braille display",
              "through BRLTTY (install it; it finds most USB and Bluetooth displays): the same braille, and the "
              "display's own keys move through a longer text")
        check(s, c, "braille_caret", "The display shows the line you type in",
              "with the text cursor marked (dots 7 and 8); a routing key moves the cursor to that letter")
        from .. import brailledisplay
        self.display_note = label("" if brailledisplay.installed() else tr(
            "BRLTTY is not installed: on Linux the brltty package, on Windows BRLTTY for Windows."), "faint", wrap=True)
        c.wide(self.display_note)
        self.braille = BrailleCells(cell=32)
        c.wide(self.braille)
        self.braille_note = label("", "faint", wrap=True)
        c.wide(self.braille_note)
        self.text.textChanged.connect(self._braille_update)
        s.changed.connect(lambda k: k in ("braille_table", "braille_cells", "*") and self._braille_update())
        self._braille_update()

    def _braille_update(self):
        text = self.text.toPlainText() or tr("Type in the field above to see it in braille.")
        self.braille.set_text(text, self.store.get("braille_table"), int(self.store.get("braille_cells")))
        self.braille_note.setText("" if self.braille.by_louis else tr(
            "Basic braille: letters, digits and common punctuation only (liblouis is not installed; red cells: not "
            "known)."))

    def _card_screen(self):
        from .. import ocr
        s = self.store
        c = self.card("Text from the screen", "Text in pictures, scans or programs where it cannot be selected: "
                      "point at it with the mouse and use your gesture to hear the word, the sentence or the "
                      "paragraph there, or pick a part of the screen. Read offline (OCR): the screen picture is not "
                      "saved or sent.")
        from .widgets import lab as _lab
        _lab(self.store, c)
        found = ocr.engine_for(s.get("ocr_engine")) is not None
        if not found:
            c.wide(label(tr("No OCR engine is installed: run install-dev.sh, or on Linux: sudo apt install "
                            "tesseract-ocr tesseract-ocr-nld"), None, wrap=True))
        combo(s, c, "ocr_engine", "Read with", [(e, n) for e, n in OCR_ENGINES if ocr.installed(e)]
              or list(OCR_ENGINES), (
                  "PaddleOCR reads text over pictures, in games and in columns much better, and is quicker on a whole "
                  "screen; Tesseract keeps a few more accents and special signs"))
        row = QWidget()
        h = FlowLayout(row)
        h.setContentsMargins(0, 0, 0, 0)
        for text, kind in (("Read a part of the screen", "read"), ("Copy text from a part of the screen", "copy")):
            b = button(tr(text))
            b.setEnabled(bool(found))
            b.clicked.connect(lambda _=False, k=kind: self.app and self.app.screen_text_start(k, "region"))
            h.addWidget(b)
        h.addStretch(1)
        c.wide(row)
        c.wide(label("Read or copied by:", "faint"))
        binding_rows(c, s, lambda b: b["action"] in ("read_screen", "copy_screen", "hover_read"),
                     binding("Brows_Up_x3", "read_screen"), empty=tr("No binding reads yet."))
        self.hover = Switch(tr("Read what I rest the pointer on"))
        self.hover.setChecked(bool(s.get("read_hover")))
        self.hover.setEnabled(bool(found))
        self.hover.toggled.connect(lambda v: s.set("read_hover", v))
        s.changed.connect(lambda key: self.hover.setChecked(bool(s.get("read_hover")))
                          if key in ("read_hover", "*") else None)
        c.add("", self.hover, help_text=tr("rest the pointer on a text and it is read aloud; move on to the next word "
                                           "(the same spot is not read twice). Off while you work normally"))
        combo(s, c, "read_hover_what", "Then read", [("word", "the word"), ("sentence", "the whole sentence")])
        slider(s, c, "read_hover_s", "Rest for", 0.4, 3.0, 0.1, " s", "how long the pointer rests before it is read")

    def live(self, snap):
        sp = getattr(self.app, "speaker", None)
        text = tr("reading aloud…") if sp is not None and sp.speaking else ""
        if sp is not None and sp.error:
            text = tr("could not read aloud: %s") % sp.error
        if self.state.text() != text:
            self.state.setText(text)
        d = getattr(self.app, "dictation", None)
        text = ""
        if d is not None:
            text = (tr("listening… (the same again writes it down)") if d.recording else
                    tr("writing it down…") if d.working else
                    tr("could not dictate: %s") % d.error if d.error else "")
        if self.dictate_state.text() != text:
            self.dictate_state.setText(text)
        stop = d is not None and d.recording
        if self.dictate_b.text() != (tr("Write it down") if stop else tr("Dictate")):
            self.dictate_b.setText(tr("Write it down") if stop else tr("Dictate"))
