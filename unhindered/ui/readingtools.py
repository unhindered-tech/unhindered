"""Reading and writing in other programs (the app window's part): read aloud, saving as audio, braille, text from the screen, reading from the text cursor and by unit, exploring a window, focus and progress reading, the screen reader, dictation and typing into other programs."""
import threading
import time
from PySide6.QtCore import Qt, QTimer
from ..i18n import tr
from . import theme
from .appshared import COPY_WAIT_MS, CURSOR_ACTIONS, EXPLORE_BACK_MS, EXPLORE_FRAME_MS, LIGHT_REFRESH_S, NEW_KEYBOARD_MS, PASTE_WAIT_MS, REFOCUS_MS, UNIT_KEY_MS, UNIT_MOST_KEYS, UNIT_WAIT_MS, level_bar, restore_clipboard, save_clipboard


class ReadingTools:
    """Methods of the app window (ui/app.py Window)."""

    def read_aloud(self, text, spell=False, lang=None, voice=None):
        """Read a text aloud with the voice of its language (told apart per text, unless lang says which one: then
        all of it is read in that language); voice: with that voice instead of the one set for the language; spell:
        letter by letter, with that language's letter names."""
        from .. import speech
        from ..i18n import current
        if self.speaker is None:
            self.speaker = speech.Speaker()
        self.speaker.error = None
        self.hover_reading = False              # (a reading of the rested-on word sets it again after this call)
        lang = speech.language_of(voice) or (lang if lang in speech.VOICES else None)
        known = lang                            # (a pad's phrases: its own language, not guessed)
        lang = lang or speech.guess_language(text, "nl" if current() == "nl" else "en")
        if spell:
            self.speaker.say(speech.spell(text, lang), voice=voice or speech.voice_for(lang, self.store.cfg),
                             speed=self.store.get("read_speed"), calm=True)
        else:
            parts, calm = self._reading_parts(text, lang, mixed=not known, voice=voice)
            self.speaker.say(text, voice=voice or speech.voice_for(lang, self.store.cfg), speed=self.store.get("read_speed"),
                             calm=calm, parts=parts)
        if self.store.get("braille_show") and not spell:
            self._braille_strip(text)
        self._braille_display(text)

    def save_audio(self, text, path=None, lang=None, voice=None):
        """Save a text as speech (WAV) with the voice of its language (lang, voice: as read_aloud); asks where (the person's Music or home folder
        first) unless path is given. The result is shown as a note when done."""
        from pathlib import Path
        from .. import speech
        from ..i18n import current
        if not text.strip():
            self.note(tr("Type or paste a text first."), theme.WARN)
            return None
        if path is None:
            from PySide6.QtWidgets import QFileDialog
            start = Path.home() / "Music"
            start = (start if start.is_dir() else Path.home()) / (tr("read aloud") + ".wav")
            path, _ = QFileDialog.getSaveFileName(self, tr("Save as audio"), str(start), tr("Sound (*.wav)"))
            if not path:
                return None
            if not path.lower().endswith(".wav"):
                path += ".wav"
        if self.speaker is None:
            self.speaker = speech.Speaker()
        known = speech.language_of(voice) or (lang if lang in speech.VOICES else None)
        lang = known or speech.guess_language(text, "nl" if current() == "nl" else "en")
        self.audio_saved = None
        self.note(tr("Saving as audio…"), theme.ACCENT)

        def done(p, error):                     # (the speech thread: the window shows it on its next tick)
            self.audio_saved = (p, error)
        parts, calm = self._reading_parts(text, lang, mixed=not known, voice=voice)
        return self.speaker.save(text, path, voice or speech.voice_for(lang, self.store.cfg), self.store.get("read_speed"), done,
                                 calm=calm, parts=parts)

    def _reading_parts(self, text, lang, mixed=True, voice=None):
        """What read aloud and Save as audio say: [(text, voice)] and whether to use the calm voice. A sentence
        clearly in the other language gets that language's voice (read_mixed; speech.language_parts); strings that
        are not words are spelled with that part's letter names (read_spell_odd; oddwords.py), and then the calm
        voice (its letters came out clearer)."""
        from .. import speech
        split = speech.language_parts(text, lang) if mixed and self.store.get("read_mixed") else [(lang, text)]
        parts, calm = [], False
        for part_lang, part in split:
            if self.store.get("read_spell_odd"):
                from ..oddwords import prepare
                part, spelled = prepare(part, part_lang)
                calm = calm or spelled
            parts.append((part, voice or speech.voice_for(part_lang, self.store.cfg)))
        return parts, calm

    def _braille_display(self, text, explored=False):
        """What is said, on a braille display too (brailledisplay.py, through BRLTTY), when switched on. Connected
        at first use; a failure is told once (and on the Reading page), then tried again only after the setting
        changes."""
        if not text or not self._display_open():
            return
        from .. import braille
        self.display.show(braille.translate(text, self.store.get("braille_table"))[0])
        self.display_explored, self.display_line = explored, None

    def _display_open(self):
        """The braille display, connected at first use (switched on): True when there is one."""
        if not self.store.get("braille_display"):
            return False
        if self.display is None:
            if self.display_failed:
                return False
            from .. import brailledisplay
            d = brailledisplay.Display(host=brailledisplay.host_default())
            if not d.open():
                self.display_failed = d.error
                self.note(tr("No braille display: %s") % d.error, theme.WARN)
                return False
            d.routed = lambda i, d=d: setattr(d, "routed_at", i)    # (the display's key thread: taken in _tick)
            self.display = d
        return True

    def _braille_caret(self):
        """The line the text cursor is in, on the braille display, when it moved or the text changed (what was said
        stays until then); the cursor's cell marked with dots 7 and 8."""
        if not self.store.get("braille_caret") or not self._display_open() or not self._need_cursor_watch():
            return
        got = self.cursor_watch.text_at_caret()
        if not got or got == self.caret_shown:
            return
        self.caret_shown = got
        from .. import braille
        from ..sentences import line_at
        text, at = got
        start, end = line_at(text, at)
        line = text[start:end]
        cells, pos, _ = braille.translate(line, self.store.get("braille_table")) if line else ("", [], False)
        col = at - start
        k = next((i for i, p in enumerate(pos) if p >= col), len(cells))
        if k >= len(cells):
            cells += "\u2800"
        cells = cells[:k] + chr(ord(cells[k]) | 0xC0) + cells[k + 1:]
        self.display.show(cells, at=k)
        self.display_explored, self.display_line = False, (start, list(pos), len(line), at)

    def _braille_route_caret(self, i):
        """A routing key over the typed line: the text cursor moved to that letter (arrow keys, as read_unit)."""
        from .. import keynames
        start, pos, length, at = self.display_line
        to = start + (pos[i] if i < len(pos) else length)
        if to == at:
            return
        self._press_keys([keynames.parse("right" if to > at else "left")] * min(abs(to - at), UNIT_MOST_KEYS))

    def _braille_display_sync(self, key):
        if key in ("braille_display", "*"):
            self.display_failed = None
            if not self.store.get("braille_display") and self.display is not None:
                self.display.close()
                self.display = None

    def _braille_strip(self, text):
        """The text being read aloud, in braille, in a strip at the bottom of the screen (until 3 s after it was
        last shown per 10 words)."""
        from .brailleview import BrailleStrip
        strip = getattr(self, "braille_strip", None)
        if strip is None or strip.table != self.store.get("braille_table") or \
                strip.width_cells != int(self.store.get("braille_cells")):
            if strip is not None:
                strip.close()
            strip = self.braille_strip = BrailleStrip(self.screen(), self.store.get("braille_table"),
                                                      int(self.store.get("braille_cells")))
        strip.show_text(text)
        QTimer.singleShot(int(3000 + 1000 * len(text.split()) / 10 * 4), lambda s=strip, t=text: (
            s.view.text == t and s.hide()))

    def screen_text_start(self, kind, what=""):
        """Text from the screen (ui/screentext.py): kind "read" (aloud) or "copy" (to the clipboard)."""
        if self.screen_text is None:
            from .screentext import ScreenText
            self.screen_text = ScreenText(self)
            self.screen_text.result.connect(self._screen_text)
            self.screen_text.failed.connect(lambda m: (self.screen_text.restore_window(), self.note(m, theme.BAD)))
            self.screen_text.busy_changed.connect(lambda b: b and self.screen_text.kind != "hover" and self.note(
                tr("Reading the screen…"), theme.ACCENT))
        self.screen_text.start(kind, what)

    def _screen_text(self, kind, text):
        self.screen_text.restore_window()
        if kind == "hover":                     # the rested-on word: just said (no notes while moving around)
            if not self.store.get("read_hover"):
                return                          # (switched off while the screen was being read)
            speaking = self.speaker is not None and self.speaker.speaking
            if text.strip() and not (speaking and text == getattr(self, "hover_text", None)):   # (following a
                self.hover_text = text                  # sentence with the pointer does not start it again)
                self.read_aloud(text)
                self.hover_reading = True
            return
        if not text.strip():
            self.note(tr("No text found there"), theme.WARN)
        elif kind == "copy":
            from PySide6.QtGui import QGuiApplication
            QGuiApplication.clipboard().setText(text)
            self.note(tr("Copied: %d words") % len(text.split()), theme.OK)
        else:
            self.note(tr("Reading aloud: %d words") % len(text.split()), theme.OK)
            self.read_aloud(text)

    def _cursor_sync(self):
        """Reading from the text cursor needs to know which text field the cursor is in: a watcher (caret.py) runs
        while a binding has the action (it switches on the desktop's accessibility interface meanwhile)."""
        want = self._feature("reading") and (any(
            b["action"] in CURSOR_ACTIONS and b.get("enabled", True) for b in self.store.get("bindings"))
            or self._pads_use_cursor())
        if want and self.cursor_watch is None:
            from ..caret import CaretWatcher
            w = CaretWatcher()
            if w.start():
                self.cursor_watch = w
            else:
                print("unhindered: reading from the cursor: %s" % w.error, flush=True)
        elif not want and self.cursor_watch is not None:
            self.cursor_watch.stop()
            self.cursor_watch = None

    def _pads_use_cursor(self):
        """Whether a pad that a binding opens has a cell that reads where you type or explores (it needs the
        text-cursor watcher, which switches the desktop's accessibility interface on: never for pads not in use)."""
        from .. import pads
        opened = {b.get("keys") or "Keyboard" for b in self.store.get("bindings")
                  if b["action"] == "pad" and b.get("enabled", True)}
        try:
            return any(isinstance(o, str) and o.startswith(tuple("do:%s:" % a for a in CURSOR_ACTIONS))
                       for name, p in pads.load().items() if name in opened for c in p["cells"]
                       for tier in c.get("options", []) for o in (tier if isinstance(tier, list) else [tier]))
        except (KeyError, TypeError, AttributeError):
            return False

    def _need_cursor_watch(self):
        """Started at first use when nothing asked for it before (a pad edited since): True when it runs."""
        if self.cursor_watch is None and self._feature("reading"):
            from ..caret import CaretWatcher
            w = CaretWatcher()
            if w.start():
                self.cursor_watch = w
        return self.cursor_watch is not None

    def read_from_cursor(self, lang=None):
        """Read aloud from the start of the sentence the text cursor is in, to the end of its text; again = stop.
        lang: all of it in that language (else told apart per sentence); "sentence" / "word": only the one at the
        text cursor."""
        if self.speaker is not None and self.speaker.speaking:
            self.stop_reading()
            return
        from ..caret import sentence_start
        got = self.cursor_watch.text_at_caret() if self._need_cursor_watch() else None
        if got is None:
            self.note(tr("Put the text cursor in the text first (click in it or move it once)."), theme.WARN)
            return
        text, at = got
        from ..caret import sentence_spans
        spans = sentence_spans(text, sentence_start(text, at))
        if lang == "sentence":
            from ..sentences import span_at
            end = (span_at(text, at) or (0, 0))[1]      # (a very long one is in several pieces)
            spans = [x for x in spans if x[1] <= end]
        elif lang == "word":
            from ..sentences import word_at
            got = word_at(text, at)
            spans = [got] if got else []
        lang = None if lang in ("sentence", "word") else lang
        if not spans:
            self.note(tr("Nothing to read after the cursor"), theme.WARN)
            return
        self.read_spans(text, spans, lang)

    def read_unit(self, what):
        """"next word", "this line", "previous sentence" ...: next / previous first move the text cursor with the
        program's own keys (Ctrl+Right for a word, Down for a line; a sentence by counting characters), then the
        unit at the cursor is read (a character spelled). Nothing left that way: said too."""
        from .. import keynames
        from ..sentences import MOVE_KEYS, UNITS, sentence_step
        way, _, unit = what.partition(" ")
        if unit not in UNITS or way not in ("this", "next", "previous"):
            return
        got = self.cursor_watch.text_at_caret() if self._need_cursor_watch() else None
        if got is None:
            self.note(tr("Put the text cursor in the text first (click in it or move it once)."), theme.WARN)
            return
        if way == "this":
            self._say_unit(got, unit, None)
            return
        if unit == "sentence":
            to = sentence_step(got[0], got[1], way)
            if to is None:
                self._say_unit(got, unit, way)
                return
            presses = [keynames.parse("right" if to > got[1] else "left")] * min(abs(to - got[1]), UNIT_MOST_KEYS)
        else:
            presses = [keynames.parse(MOVE_KEYS[(way, unit)])]
        self._press_keys(presses)
        QTimer.singleShot(UNIT_WAIT_MS + UNIT_KEY_MS * len(presses), lambda: self._say_unit(got, unit, way))

    def explore(self, way, element=None):
        """Step through the window in front element by element (explore.py): said like a focus ("OK, button"), framed
        on the screen; act on it, give it the keyboard, or put the pointer on it. One step at a time: a step asked
        while one runs is dropped (programs may answer slowly)."""
        from .. import explore
        from ..system import PLATFORM
        from . import busy
        if getattr(self, "_exploring", False):
            return
        if self.walk is None:
            if PLATFORM == "windows":
                from ..platforms import winuia
                tree = winuia.ask(winuia.WinTree, 2.0)
            else:
                self._need_cursor_watch()
                address = getattr(self.cursor_watch, "address", None)
                tree = explore.LinuxTree(address) if address else None
            if tree is None:
                self.note(tr("Exploring windows does not work here (no accessibility interface)."), theme.WARN)
                return
            self.walk = explore.Walk(tree)
        focus = getattr(self.cursor_watch, "focused", None) if PLATFORM != "windows" else None
        if PLATFORM != "windows" and focus is None and element is None:
            self.note(tr("Click in the window or press Tab once first: then exploring starts there."), theme.WARN)
            return
        walk = self.walk

        if element is not None:
            focus = element                     # (going to an element picked from a list)

        def work():
            if PLATFORM == "windows":
                from ..platforms import winuia
                return winuia.ask(lambda: explore.run(walk, way, focus), 4.0 if not way.startswith(("list", "read"))
                                  else 20.0)
            return explore.run(walk, way, focus)
        self._exploring = True
        busy.run("explore", tr("Asking the window…"), work, self._explored(way))

    def _explored(self, way):
        def then(out):
            self._exploring = False
            if isinstance(out, Exception) or not out:
                self.read_aloud(tr("No window to explore"))
                return
            from ..focusread import describe
            if way == "read on":
                self._explore_read(out.get("parts") or [])
                return
            if way.startswith("list "):
                self._explore_list(way[5:], out.get("found") or [])
                return
            words = []
            edge = out.get("edge")
            if out.get("row"):                  # (a table cell: its column's header when moving sideways, its words,
                info = out.get("info") or {}    # where it is)
                words = [out.get("header") or "", info.get("name") or info.get("value") or tr("blank"),
                         tr("row %d, column %d") % (out["row"], out["column"])]
                self.read_aloud(". ".join(w for w in words if w))
                self.display_explored = True    # (what the display shows: the cell the explorer is on)
                self._explore_frame(self._explore_rect(out.get("rect")))
                return
            if edge in ("cell right", "cell left", "cell below", "cell above"):
                self.read_aloud({"cell right": tr("end of the row"), "cell left": tr("start of the row"),
                                 "cell below": tr("bottom of the table"), "cell above": tr("top of the table")}[edge])
                return
            if out.get("none") == "cell":
                self.read_aloud(tr("not in a table"))
                return
            if out.get("none"):
                words.append({"heading": tr("no more headings"), "link": tr("no more links"),
                              "field": tr("no more form fields"), "button": tr("no more buttons"),
                              "list": tr("no more lists"), "table": tr("no more tables")}.get(out["none"], ""))
            if edge:
                words.append({"next": tr("end of the window"), "previous": tr("start of the window"),
                              "parent": tr("top of the window"), "child": tr("nothing inside")}.get(edge, ""))
            if way == "activate":                # (a program's own name for its action, "click": the new state said)
                done = out.get("done")
                words.append({"pressed": tr("pressed"), "selected": tr("selected"), "checked": tr("checked"),
                              "not checked": tr("not checked"), "expanded": tr("expanded"),
                              "collapsed": tr("collapsed"), "": tr("nothing to press here")}.get(done, ""))
            elif way == "focus":
                words.append(tr("has the keyboard") if out.get("focused") else tr("cannot get the keyboard"))
            if way not in ("activate", "focus") or not words[-1]:
                words.append(describe(out.get("info")))
            self.read_aloud(". ".join(w for w in words if w))
            self.display_explored = True        # (what the display shows: what the explorer is on)
            rect = self._explore_rect(out.get("rect"))
            self._explore_frame(rect)
            if way == "pointer" and rect is not None:
                from PySide6.QtGui import QCursor
                QCursor.setPos(int(rect[0] + rect[2] / 2), int(rect[1] + rect[3] / 2))
        return then

    @staticmethod
    def _explore_rect(rect):
        """A rectangle from the tree in the window's coordinates (Windows: real pixels -> Qt's)."""
        from ..system import PLATFORM
        if rect is not None and PLATFORM == "windows":
            from ..platforms.wincaret import to_qt
            rect = to_qt(rect)
        return rect

    def _explore_list(self, kind, found):
        """The page's headings, links ... in a list window; the one picked: the explorer goes there."""
        if not found:
            self.read_aloud({"heading": tr("no headings"), "link": tr("no links"), "field": tr("no form fields"),
                             "button": tr("no buttons"), "list": tr("no lists"), "table": tr("no tables")}.get(kind, ""))
            return
        from .explorelist import ExploreList
        d = ExploreList(kind, found)
        d.setWindowFlag(Qt.WindowStaysOnTopHint)
        self.read_aloud(tr("%d found") % len(found))
        if d.exec() and d.picked is not None:
            QTimer.singleShot(EXPLORE_BACK_MS, lambda: self.explore("go", d.picked))

    def _explore_read(self, parts):
        """Reading on from the explorer (say all): each part tagged, so the one being heard is framed and the
        explorer stays where reading stopped (_explore_follow)."""
        from .. import speech
        from ..i18n import current
        if not parts:
            self.read_aloud(tr("Nothing to read here"))
            return
        if self.speaker is None:
            self.speaker = speech.Speaker()
        self.speaker.error = None
        lang = speech.guess_language(" ".join(p[0] for p in parts), "nl" if current() == "nl" else "en")
        voice = speech.voice_for(lang, self.store.cfg)
        self.speaker.say("", voice=voice, speed=self.store.get("read_speed"),
                         parts=[(words, voice, ("explore", i)) for i, (words, _, _) in enumerate(parts)])
        self._explore_parts, self._explore_heard = parts, None

    def _explore_follow(self):
        """While reading on: the part being heard framed, the explorer moved onto it (stopping leaves it there)."""
        parts = getattr(self, "_explore_parts", None)
        if not parts:
            return
        sp = self.speaker
        tag = sp.playing if sp is not None and sp.speaking else None
        if not (isinstance(tag, tuple) and tag[:1] == ("explore",)):
            if sp is None or not sp.speaking:
                self._explore_parts = None
                self._explore_frame(None)
            return
        if tag[1] != self._explore_heard and tag[1] < len(parts):
            self._explore_heard = tag[1]
            words, rect, element = parts[tag[1]]
            if self.walk is not None:
                self.walk.here = element
            self._braille_display(words, explored=True)
            from ..system import PLATFORM
            if rect is not None and PLATFORM == "windows":
                from ..platforms.wincaret import to_qt
                rect = to_qt(rect)
            self._explore_frame(rect)

    def _explore_frame(self, rect):
        """The element being explored, framed on the screen (for anyone looking along); gone after a while."""
        if self.explore_light is None:
            from .readlight import ReadLight
            self.explore_light = ReadLight()
            self._explore_hide = QTimer(self, singleShot=True, interval=EXPLORE_FRAME_MS)
            self._explore_hide.timeout.connect(lambda: self.explore_light.show_boxes([]))
        self.explore_light.show_boxes([rect] if rect else [])
        self._explore_hide.start()

    def _say_unit(self, before, unit, way):
        """Read the unit at the text cursor; way: the cursor was just moved (it did not move: the text ends there)."""
        from .. import speech
        from ..i18n import current
        from ..sentences import plain, unit_at
        got = self.cursor_watch.text_at_caret() if self.cursor_watch is not None else None
        if got is None:
            return
        text, at = got
        if way is not None and at == before[1] and unit != "sentence":
            self.read_aloud(tr("end of the text") if way == "next" else tr("start of the text"))
            return
        span = unit_at(text, at, unit)
        if span is None or not text[span[0]:span[1]].strip():
            ch = text[at:at + 1]                # (a line's end: Ctrl+Left stops there in some programs)
            self.read_aloud({"\n": tr("new line"), "\t": tr("a tab"), " ": tr("space")}.get(ch, tr("blank")))
            return
        words = text[span[0]:span[1]]
        if unit == "character":
            lang = "nl" if current() == "nl" else "en"
            self.read_aloud(words if not words.isalnum() else speech.spell(words, lang).strip() or words, lang=lang)
            return
        self.read_aloud(plain(words))

    def read_spans(self, text, spans, lang=None):
        """Read sentences of a text field aloud one by one, each tagged with its place (start, end), so the one being
        heard can be highlighted on the screen (read_highlight)."""
        from .. import speech
        from ..i18n import current
        from ..sentences import plain
        if self.speaker is None:
            self.speaker = speech.Speaker()
        self.speaker.error = None
        known = lang if lang in speech.VOICES else None
        lang = known or speech.guess_language(" ".join(text[a:b] for a, b in spans),
                                              "nl" if current() == "nl" else "en")
        parts, calm = [], False
        for a, b in spans:
            sentence = plain(text[a:b])
            if self.store.get("read_mixed") and not known:      # (each sentence in its own language; unclear ones go on as before)
                lang = speech.language_parts(sentence, lang)[0][0]
            said = sentence
            if self.store.get("read_spell_odd"):
                from ..oddwords import prepare
                said, spelled = prepare(sentence, lang)
                calm = calm or spelled
            parts.append((said, speech.voice_for(lang, self.store.cfg), (a, b)))
        self.speaker.say(text, voice=speech.voice_for(lang, self.store.cfg), speed=self.store.get("read_speed"),
                         calm=calm, parts=parts)
        self._light_tag = None

    def _read_light(self):
        """The sentence being heard (reading from the cursor), highlighted on the screen; gone when reading ends."""
        sp = self.speaker
        tag = sp.playing if sp is not None and sp.speaking else None
        if isinstance(tag, tuple) and tag[:1] == ("explore",):
            tag = None                          # (reading on from the explorer: _explore_follow frames those)
        now = time.monotonic()
        fresh = getattr(self, "_light_boxes", None)            # boxes asked again in the background (see below)
        if fresh is not None and fresh[0] == tag:
            self._light_boxes = None
            if self.read_light is not None and fresh[1] and fresh[1] != self.read_light.boxes_at:
                self.read_light.show_boxes(fresh[1], self.store.get("ruler_colour"))
        if tag == getattr(self, "_light_tag", None):
            if isinstance(tag, tuple) and self.read_light is not None and self.cursor_watch is not None \
                    and now - getattr(self, "_light_asked", 0) >= LIGHT_REFRESH_S \
                    and not getattr(self, "_light_busy", False):
                self._light_asked, self._light_busy = now, True    # the window may have moved or scrolled
                watch = self.cursor_watch

                def ask():
                    try:
                        self._light_boxes = (tag, watch.range_boxes(*tag))
                    finally:
                        self._light_busy = False
                threading.Thread(target=ask, daemon=True).start()
            return
        self._light_tag, self._light_asked = tag, now
        boxes = []
        if isinstance(tag, tuple) and self.store.get("read_highlight") and self.cursor_watch is not None:
            boxes = self.cursor_watch.range_boxes(*tag)
        if boxes or self.read_light is not None:
            if self.read_light is None:
                from .readlight import ReadLight
                self.read_light = ReadLight()
            self.read_light.show_boxes(boxes, self.store.get("ruler_colour"))

    def _focus_sync(self):
        """Say what gets the focus, in any program and in this app (focusreader.py): on while the setting is."""
        want = bool(self.store.get("focus_speak")) and self._feature("reading")
        if want and self.focus_reader is None:
            from .focusreader import FocusReader
            self.focus_reader = FocusReader()
            self.focus_reader.said.connect(self._say_focus)
            if not self.focus_reader.start():
                print("unhindered: focus reading in other programs: %s" % self.focus_reader.error, flush=True)
            self._preload_voice()
        elif not want and self.focus_reader is not None:
            self.focus_reader.stop()
            self.focus_reader = None

    def _progress_sync(self):
        """Progress bars in the program in front said at each step (progressread.py): on while the setting is."""
        step = self.store.get("progress_say")
        want = step in ("10", "25") and self._feature("reading")
        if self.progress_watch is not None and (not want or self.progress_watch.steps.step != int(step)):
            self.progress_watch.stop()
            self.progress_watch = None
        if want and self.progress_watch is None:
            from ..progressread import ProgressWatcher
            pw = ProgressWatcher(step=int(step))
            pw.said.connect(lambda level: self.read_aloud(tr("%d percent") % level))
            if pw.start():
                self.progress_watch = pw
            else:
                print("unhindered: saying progress bars: %s" % pw.error, flush=True)

    def face_check(self):
        """Say (and show) how the person is in the camera's picture: in view, where, near or far, the light
        (facecheck.py; before or during a video call)."""
        from .. import facecheck
        snap = self.runner.snapshot if self.runner is not None else None
        eng = self.runner.engine if self.runner is not None else None
        if snap is None:
            text = tr("The camera is not running.")
        elif eng is not None and eng.face_off:
            text = tr("Face tracking is off (Features page).")
        else:
            points = [(lm.x, lm.y) for lm in snap.landmarks] if snap.landmarks else None
            text = facecheck.sentence(facecheck.measure(points, snap.frame))
        self.read_aloud(text)
        self.note(text, theme.ACCENT)

    def _preload_voice(self):
        """The voice of the app's language loaded ahead (reading what gets the focus should start at once)."""
        from .. import speech
        from ..i18n import current
        if self.speaker is None:
            self.speaker = speech.Speaker()
        self.speaker.preload(speech.voice_for("nl" if current() == "nl" else "en", self.store.cfg))

    def _say_focus(self, text):
        """A new focus: what was being said stops (as with a screen reader, the newest counts)."""
        self.read_aloud(text)

    def _hover_sync(self):
        was = self.hover.timer.isActive()
        self._hover_on()
        if was and not self.hover.timer.isActive() and getattr(self, "hover_reading", False):
            self.stop_reading()                 # switched off: what it was saying stops too (other readings go on)
            self.hover_reading = False

    def _hover_on(self):
        from .. import ocr
        self.hover.set_on(bool(self.store.get("read_hover")) and self._feature("reading")
                          and ocr.engine_for(self.store.get("ocr_engine")) is not None,
                          float(self.store.get("read_hover_s")))

    def screen_reader(self, command):
        """A command for the person's own screen reader (screenreader.py): its keys pressed in the program in front;
        "start" starts or ends it. Not running: said, with the way to start it (keys would do nothing, or something
        else, in the program in front)."""
        from .. import screenreader as sr
        from . import busy
        name = sr.reader()
        engine = self.runner.engine if self.runner is not None else None
        pad = engine.pad if engine is not None else None
        # (NVDA / Narrator are Windows programs, Orca a Linux one: the other system's pad was opened here)
        other = tr("The %s pad is for another system; here its commands go to %s.") % (pad.pad["name"], name) + " " \
            if pad is not None and pad.pad["name"] in ("NVDA", "Orca") and pad.pad["name"] != sr.pad_name() else ""

        def work():
            on = sr.running()
            if command != "start":
                return on, None, sr.installed(), sr.presses(command) if on else []
            return on, sr.stop() if on else sr.start(), True, []

        def then(got):
            if isinstance(got, Exception):
                got = (False, str(got), True, [])
            on, error, there, presses = got
            if error:
                self.note(tr("%s: %s") % (name, error), theme.BAD)
            elif command == "start":
                self.note((tr("%s stops") if on else tr("%s starts: it takes a few seconds")) % name, theme.OK)
            elif not there:
                self.note(tr("%s is not installed on this computer") % name, theme.WARN)
            elif not on:
                self.note(other + tr("%s is not running, so it cannot read. Start it with \"Start / stop %s\" on the %s "
                                     "pad, or on the Visual aids page.") % (name, name, name), theme.WARN)
            elif not presses:
                self.note(other + tr("%s has no such command") % name, theme.WARN)
            else:
                if presses[0] == [sr.NUMLOCK]:
                    self.note(tr("Num Lock is switched off: %s's commands on the number pad need that") % name,
                              theme.ACCENT)
                self._press_keys(presses)
        busy.run("screen reader", tr("Screen reader…"), work, then)

    def stop_reading(self):
        if self.speaker is not None:
            self.speaker.stop()

    def read_selection(self, spell=False, lang=None):
        """Read the selected text aloud (lang: in that language, else guessed): copied with Ctrl+C in the program that has it, read, and the clipboard put
        back as it was (every kind of content). Nothing selected: nothing is read (never the clipboard's old
        content). X's selection buffer keeps a selection after it is gone and some text fields never put theirs
        there, so it is read only in a terminal (where Ctrl+C stops the running program) or when the focused window
        is unknown."""
        from PySide6.QtGui import QClipboard, QGuiApplication
        from ..system import focused_window_class, is_terminal
        cb = QGuiApplication.clipboard()
        if cb.supportsSelection():
            cls = focused_window_class()
            if cls is None or is_terminal(cls):
                self._say_selected(cb.text(QClipboard.Selection).strip(), spell, lang)
                return
        saved = save_clipboard()
        cb.clear()
        from ..keynames import CODES
        wait, done = 0, []

        def finish(final=False):
            """The program copied (or the time is up): read it, then the clipboard as the person left it."""
            text = cb.text().strip()
            if done or not (text or final):
                return
            done.append(True)
            try:
                cb.dataChanged.disconnect(on_change)
            except (RuntimeError, TypeError):
                pass
            restore_clipboard(saved)
            self._say_selected(text, spell, lang)
        on_change = lambda: finish()            # noqa: E731
        cb.dataChanged.connect(on_change)
        try:
            from ..system import clipboard_keys, focused_program
            wait = self._press_combo(tuple(CODES[k] for k in clipboard_keys("copy", focused_program())))
        except Exception as e:                  # no keyboard output on this system: nothing can be copied
            print("unhindered: read aloud: could not copy the selection (%s)" % e, flush=True)
        QTimer.singleShot(wait + COPY_WAIT_MS, lambda: finish(final=True))

    def _say_selected(self, text, spell, lang=None):
        if text:
            self.read_aloud(text, spell, lang)
        else:
            self.note(tr("Nothing selected: nothing to read"), theme.WARN)

    def _press_keys(self, presses):
        """Key presses one after the other ([[codes of one press], ...]) in the program that has the focus."""
        engine = self.runner.engine if self.runner is not None else None
        mouse = engine.mouse if engine is not None else None
        if mouse is not None:
            mouse.type_keys([list(p) for p in presses])
            return
        for p in presses:
            self._press_combo(p)

    def _press_combo(self, codes):
        """Press a key combination in the program that has the focus (Ctrl+C, Ctrl+V). Through the tracker's own
        virtual keyboard when it runs (the desktop knows it already); otherwise through one kept for this, which
        the desktop needs a moment to add the first time. -> ms until the keys have gone out."""
        engine = self.runner.engine if self.runner is not None else None
        mouse = engine.mouse if engine is not None else None
        if mouse is not None:
            mouse.type_keys([list(codes)])
            return 100                          # (queued: sent within a few output steps)
        import time
        if self._keys is None:
            from ..outputs import VirtualMouse
            self._keys = VirtualMouse()
            self._keys_ready = time.monotonic() + NEW_KEYBOARD_MS / 1000

        def press(codes, keys=self._keys):
            for code in codes:
                keys.button(True, code)
            for code in reversed(codes):
                keys.button(False, code)
        wait = int(max(getattr(self, "_keys_ready", 0) - time.monotonic(), 0) * 1000)
        waiting = getattr(self, "_keys_waiting", None)
        if wait or waiting:                     # every press waits until the desktop added the keyboard, in order:
            if waiting is None:                 # one queue and one timer (a timer per press could fire out of order:
                self._keys_waiting = waiting = []   # "g" + space went out as space + "g")

                def flush():
                    queued, self._keys_waiting = self._keys_waiting, None
                    for c in queued or ():
                        press(c)
                QTimer.singleShot(wait, flush)
            waiting.append(list(codes))
            return wait
        press(codes)
        return 0

    def dictate(self):
        """Start dictation; the second time: stop, and the text is written into the program you are in."""
        from .. import dictation
        d = self.dictation
        model = self.store.get("dictate_model") or None
        if d is None or (not d.recording and not d.working and (d.model, d.language, d.device, d.listener) != (
                model or d.model, self.store.get("dictate_language"), self.store.get("voice_device") or None,
                self.voice)):
            from ..i18n import current
            d = self.dictation = dictation.Dictation(self.store.get("voice_device") or None, model,
                                                     self.store.get("dictate_language"), self.voice,
                                                     "en" if current() == "en" else "nl")
        if not d.recording and not d.working:   # starting: the text goes where you are now
            from ..system import focused_window
            self._dict_target = focused_window()
        stop_after = float(self.store.get("dictate_stop_silence") or 0)
        d.stop_after = stop_after if stop_after > 0 else None
        d.toggle()
        self._dictation_state()

    def _dictation_state(self):
        """The dictation badge on screen (also while you work in another program) and one log line per change:
        listening, writing, and how it ended (never the words themselves)."""
        d = self.dictation
        if d is None:
            return
        state = ("listening" if d.recording else "writing" if d.working else
                 ("error: %s" % d.error) if d.error else d.result)
        if state == self._dict_state:
            if d.recording and self.badge is not None:      # how loud it hears you, while listening
                self.badge.say(tr("● Listening… do it again to stop") + "   " + level_bar(d.level), theme.BAD)
            return
        self._dict_state = state
        if state is not None:
            print("unhindered: dictation %s" % state, flush=True)
        if self.badge is None:
            from .badge import Badge
            self.badge = Badge()
        if d.recording:
            self.badge.say(tr("● Listening… do it again to stop"), theme.BAD)
        elif d.working:
            self.badge.say(tr("Writing what you said…"), theme.ACCENT)
        elif d.error:
            self.badge.say(tr("Could not dictate: %s") % d.error, theme.BAD, lasting=True)
        elif d.result in ("nothing", "short"):
            self.badge.say(tr("Nothing was heard"), theme.WARN, lasting=True)
        elif d.result == "text":
            shown = d.last_text if len(d.last_text) <= 80 else d.last_text[:77] + "…"
            self.badge.say(tr("✓ Wrote: %s") % shown, theme.OK, lasting=True)
        else:
            self.badge.say(None, theme.OK)

    def write_text(self, text):
        """Put text into the window where dictation started (brought to the front again if another one has the
        keyboard now): pasted (any letters, also é and ë), then the clipboard put back as it was (every kind of
        content)."""
        from PySide6.QtGui import QGuiApplication
        from ..keynames import CODES
        from ..system import activate_window, focused_window
        cb = QGuiApplication.clipboard()
        saved = save_clipboard()
        cb.setText(text)
        target, extra = getattr(self, "_dict_target", None), 0
        if target is not None and focused_window() != target and activate_window(target):
            extra = REFOCUS_MS                  # (time for the window manager to give it the keyboard)

        def paste():
            try:
                from ..system import clipboard_keys, focused_program
                wait = self._press_combo(tuple(CODES[k] for k in clipboard_keys("paste", focused_program())))
            except Exception as e:              # no keyboard output: the text stays on the clipboard to paste
                print("unhindered: dictation: could not paste (%s); the text is on the clipboard" % e, flush=True)
                return
            QTimer.singleShot(wait + PASTE_WAIT_MS, lambda: restore_clipboard(saved))
        QTimer.singleShot(extra, paste)
