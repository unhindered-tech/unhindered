"""Word suggestions, autocorrect, learning your own words and typing echo in any program (the app window's part of them)."""
import os
import time
from PySide6.QtCore import QTimer
from ..i18n import tr
from . import theme
from .appshared import ECHO_MODES, ECHO_SAYS, FIX_KEYS_S, FIX_SETTLE_S, FULL_CHECK_S, LATE_REPORT_MS, MY_WORDS, RECENT_WORDS, UNDO_CHECK_MS, UNDO_S


class TypingTools:
    """Methods of the app window (ui/app.py Window)."""

    def _echo_sync(self):
        """Typing echo in any program (caret.TypingEcho; Reading page): words, or letters and words, said back."""
        self._keys_sync()
        want = self.store.get("echo_typing") in ECHO_MODES and self._feature("reading")
        if want and self.echo is None:
            from ..caret import TypingEcho
            e = TypingEcho()
            kt = getattr(self, "key_typing", None)
            e.typed = kt.typed if kt is not None else None     # (only what was typed on the keyboard counts)
            e.keyboard_word = (lambda: kt.state.text) if kt is not None else None
            e.keys = kt                         # (Windows: the keys say when to ask the program for its text)
            if e.start():
                e.reports.connect(lambda service, e=e: self._reported(e, service))
                e.word.connect(lambda w: self._echo_says("words") and self._echo_word(w))
                e.letter.connect(lambda ch: self._echo_says("letters") and self._echo_word(ch))
                self.echo = e
            else:
                print("unhindered: typing echo: %s" % e.error, flush=True)
        elif not want and self.echo is not None:
            self.echo.stop()
            self.echo = None

    def _echo_says(self, kind):
        """Whether typing echo says this kind ("letters" / "words") in the chosen mode."""
        return kind in ECHO_SAYS.get(self.store.get("echo_typing"), ())

    def _reported(self, watcher, service):
        """A program reported typing through the accessibility interface (also into a password field): from now on
        it is followed that way, never from the raw keyboard (which cannot tell a password field)."""
        pid = watcher.pid_of(service)
        if pid:
            self.reported_pids.add(pid)

    def _predict_sync(self):
        """Word prediction in any program (ui/suggest.py; Reading page): a watcher of what is typed, while on."""
        self._keys_sync()
        want = bool(self.store.get("predict_anywhere")) and self._feature("reading")
        if want and self.predict_watch is None:
            from ..caret import TypingEcho
            e = TypingEcho()
            kt = getattr(self, "key_typing", None)
            e.typed = kt.typed if kt is not None else None     # (only what was typed on the keyboard counts)
            e.keyboard_word = (lambda: kt.state.text) if kt is not None else None
            e.keys = kt                         # (Windows: the keys say when to ask the program for its text)
            if e.start():
                e.reports.connect(lambda service, e=e: self._reported(e, service))
                e.typing.connect(self._typing)
                e.word.connect(lambda word, e=e: self._word_done(word, e.word_before, e))
                self.predict_watch = e
            else:
                print("unhindered: word prediction: %s" % e.error, flush=True)
        elif not want and self.predict_watch is not None:
            self.predict_watch.stop()
            self.predict_watch = None
        if not want and self.suggest_strip is not None and self.suggest_strip.isVisible():
            self._suggest("", lambda: None)     # (also when the keyboard was the source)

    def _suggest_ok(self, cls=None, need_on=True):
        """Whether word suggestions may show for the program in front (predictguard.py: not in games, full-screen
        programs or programs on the "never in" list). cls: its window class as KeyTyping gives it (else asked)."""
        from .. import predictguard
        kt = getattr(self, "key_typing", None)
        if cls is None and kt is not None:
            try:
                cls = kt.front()[1]
            except Exception:                   # (unknown: decided on the rest)
                cls = None
        self.suggest_program = predictguard.names_of(cls)
        now = time.monotonic()
        if now - getattr(self, "_full_at", -1e9) >= FULL_CHECK_S:
            from .. import system
            self._full_at, self._full = now, bool(system.front_full_screen())
        g = self.store.get
        why = predictguard.why_not({k: g(k) for k in ("predict_anywhere", "predict_skip", "predict_skip_fullscreen",
                                                     "predict_skip_games", "mode")},
                                   self.suggest_program, self._full, need_on)
        if why != getattr(self, "_suggest_why", None):
            self._suggest_why = why
            if why not in (None, "off"):
                print("unhindered: word suggestions held back: %s" % why, flush=True)
        return why is None

    def _typing(self, partial, offset):
        """The word being typed changed, as the program reports it (accessibility interface): suggestions under the
        text cursor (from 2 letters), or none. Such a program is left to this from now on (key_typing ignores it)."""
        w = self.predict_watch
        pid = None
        if w is not None and w.focus is not None:
            pid = w.pid_of(w.focus[0])
            if pid:
                self.reported_pids.add(pid)
        ok = self._suggest_ok()
        if partial and not ok:
            partial = ""
        self.suggest_ctx = ("atspi", pid, w.focus if w is not None else None, offset)
        nxt = not partial and offset >= 0 and ok           # (a space typed: the next word may be suggested)
        self._suggest(partial, lambda: (w.extents(*w.focus, max(offset - 1, 0)) or "dock")
                      if w is not None and w.focus is not None else None,
                      before=getattr(w, "before", None) if w is not None else None, nxt=nxt)

    def _key_typing(self, partial, pid, cls):
        """The word being typed, from the keyboard (keytyping.py), in a program that does not report its text:
        suggestions docked at the bottom of the screen (where its text cursor is cannot be known)."""
        if self.store.get("predict_anywhere") and self._by_keys(pid, cls):
            self.suggest_ctx = ("keys", pid, None, -1)
            ok = self._suggest_ok(cls)
            kt = getattr(self, "key_typing", None)
            before = kt.state.before if kt is not None else None
            self._suggest(partial if ok else "", lambda: "dock", before=before, nxt=ok and not partial)
        elif partial and pid and self._shown_for(partial, pid):
            QTimer.singleShot(LATE_REPORT_MS, lambda: self._catch_up(partial, pid))

    def _shown_for(self, partial, pid):
        """Whether suggestions show for the start of this word, in this program, as it reported itself. (A word it never
        showed, such as a password typed in a terminal, has none.)"""
        source, at_pid = getattr(self, "suggest_ctx", (None, None))[:2]
        shown = getattr(self, "suggest_for", ("", -1))[0]
        return source == "atspi" and at_pid == pid and bool(shown) and len(partial) > len(shown) \
            and partial.startswith(shown)

    def _catch_up(self, partial, pid):
        """A letter was typed but the program did not report it (a terminal that draws much at once reports one big
        change): the suggestions follow the keyboard, else a pick would type the wrong rest of the word."""
        kt, w = getattr(self, "key_typing", None), self.predict_watch
        if kt is None or w is None or kt.state.text != partial or not self._shown_for(partial, pid) \
                or not self._suggest_ok():
            return
        _, _, focus, offset = self.suggest_ctx
        self._suggest(partial, lambda: (w.extents(*focus, max(offset - 1, 0)) or "dock") if focus else "dock",
                      before=getattr(w, "before", None))

    def _key_other(self, pid, cls):
        """Any key that is not a letter (Backspace, Escape, Tab, an arrow, a shortcut) or a click, in any program: the
        suggestions go (a click outside the text field sends no cursor report; a pick then typed into the page)."""
        if self.suggest_strip is not None and self.suggest_strip.isVisible():
            self._suggest("", lambda: None)

    def _by_keys(self, pid, cls):
        """Whether the keyboard is the way to follow typing in this program: not one that reports its text itself
        (it hides password fields; this is the first source for it), not a terminal (a password typed there is not
        shown, but its keys are pressed), not this app."""
        from ..system import is_terminal
        return pid != os.getpid() and pid not in self.reported_pids and not is_terminal(cls)

    def _keys_sync(self):
        """The keyboard source of typing (keytyping.py): on while word suggestions or typing echo are on (X11)."""
        want = (bool(self.store.get("predict_anywhere")) or self.store.get("echo_typing") in ECHO_MODES) \
            and self._feature("reading")
        kt = getattr(self, "key_typing", None)
        if want and not getattr(self, "_predict_warm", False):
            self._predict_warm = True           # (word indexes built in the background, not at the first word typed)
            import threading
            from ..wordpredict import warm
            threading.Thread(target=warm, name="word indexes", daemon=True).start()
        if want and kt is None and not getattr(self, "key_typing_failed", False):
            from ..keytyping import KeyTyping
            kt = KeyTyping()
            if kt.start():
                kt.typing.connect(self._key_typing)
                kt.word.connect(lambda w, pid, cls: self._word_done(w))
                kt.backspace.connect(lambda: self._fix_key(True))
                kt.letter.connect(lambda ch, pid, cls: self._fix_key(False))
                kt.other.connect(self._key_other)
                kt.ignore_click = self._click_on_strip
                self.key_typing = kt
            else:
                print("unhindered: following typing from the keyboard: %s" % kt.error, flush=True)
                self.key_typing_failed = True
        elif not want and kt is not None:
            kt.stop()
            self.key_typing = None

    def _click_on_strip(self):
        """A click on the suggestion strip picks a word: it must not end the word being typed."""
        from PySide6.QtGui import QCursor
        st = self.suggest_strip
        return st is not None and st.isVisible() and st.frameGeometry().contains(QCursor.pos())

    def _suggest(self, partial, place, before=None, nxt=False):
        """Suggestions for the word typed so far, placed by place() (a cursor box, "dock" or None), or none. before:
        the text before it (the word before it ranks what usually follows; from 1 letter then, else 2); nxt: nothing
        of the next word typed yet (a space was typed): what usually follows the word before (predict_next)."""
        self.suggest_for = (partial, -1)
        self.suggest_time = time.monotonic()
        self.suggest_next = False
        words = []
        if self.store.get("predict_anywhere") and (partial or (nxt and self.store.get("predict_next"))):
            from ..i18n import current
            from ..wordpredict import context, context2, suggestions
            words = suggestions(partial, getattr(self, "recent_words", []), self.store.get("predict_anywhere_lang"),
                                "nl" if current() == "nl" else "en", ctx=context(before), mine=self._mine(),
                                ctx2=context2(before))
            self.suggest_next = bool(words) and not partial
        if words and self.suggest_strip is None:
            from .suggest import SuggestStrip
            self.suggest_strip = SuggestStrip()
            self.suggest_strip.picked.connect(self.pick_suggestion)
            self.suggest_strip.moved.connect(self._strip_moved)
            self.suggest_strip.chosen.connect(self._strip_chosen)
        if self.suggest_strip is not None:
            box = place() if words else None
            st, g = self.suggest_strip, self.store.get
            st.setup(g("suggest_place"), g("suggest_size"), g("suggest_count"))
            pos = str(g("suggest_pos") or "")
            if "," in pos and st.pos_mine is None:
                from PySide6.QtCore import QPoint
                x, y = pos.split(",", 1)
                st.pos_mine = QPoint(int(float(x)), int(float(y)))
            if g("suggest_hints"):
                st.labels, st.lit_label = self._pick_labels(), self._pick_label("lit")
            else:                               # (switched off: the words alone)
                st.labels, st.lit_label = [""] * 8, ""
            prog = getattr(self, "suggest_program", None) or []
            st.program = prog[-1] if prog else ""       # (the window class: "firefox", "xed" …)
            st.show_words(words, box)
            self._suggesting(len(st.words) if words and box else 0)

    def _strip_chosen(self, key):
        """The strip's ✕ choices: hide them now, never in this program, or switch word suggestions off."""
        from .. import predictguard
        prog = (getattr(self, "suggest_program", None) or [""])[-1]
        if key == "never" and prog:
            self.store.set("predict_skip", predictguard.add(self.store.get("predict_skip"), prog))
            self.note(tr("No more word suggestions in %s (Reading & writing page: \"Never in\")") % prog, theme.OK)
        elif key == "off":
            self.store.set("predict_anywhere", False)
            self.note(tr("Word suggestions are off (Reading & writing page, or the panel icon's menu)"), theme.OK)
        elif key == "settings":                 # ⚙: the window on the suggestions' card
            self.showNormal()
            self.raise_()
            self.activateWindow()
            self.open_page("Reading")
            page = self.page("Reading")
            card = getattr(page, "suggest_card", None)
            if card is not None:
                page.ensureWidgetVisible(card, 0, 40)
        self._suggest("", lambda: None)

    def toggle_suggestions(self):
        """Word suggestions in any program on / off (a binding, the panel icon's menu)."""
        on = not self.store.get("predict_anywhere")
        self.store.set("predict_anywhere", on)
        self.note(tr("Word suggestions on") if on else tr("Word suggestions off"), theme.OK)

    def _word_done(self, word, before=None, watch=None):
        """A word was typed: kept (the last RECENT_WORDS, in memory) to tell the language apart; only words of the
        Dutch or English lists (never a name, code or password). before: the text before it, given only by programs
        that report their text (which leave password fields out): with "learn my words" on, it is counted
        (wordpredict.Personal)."""
        from ..predict import known
        if known(word, "nl") or known(word, "en"):
            self.recent_words = (getattr(self, "recent_words", []) + [word.lower()])[-RECENT_WORDS:]
        mine = self._mine()
        if mine is not None and before is not None and self._suggest_ok():
            from ..wordpredict import context
            mine.learn(word, context(before))
        if watch is not None and before is not None and self.store.get("predict_autocorrect"):
            end, sep = watch.word_end, watch.word_sep
            QTimer.singleShot(0, lambda: self._autocorrect(word, before, watch, end, sep))

    def _autocorrect(self, word, before, watch, end, sep):
        """A word was finished with a space or punctuation in a program that reports its text: replace it when it is
        clearly misspelled (wordpredict.correction), as a phone keyboard does; Backspace right after puts it back
        (_undo_check). Only while the keyboard is followed too (for the undo), only when the text before the cursor
        still ends with the word and what ended it (nothing typed since), never twice for a word put back."""
        kt = getattr(self, "key_typing", None)
        if kt is None or end is None or not sep or word.lower() in self._kept_words or not self._suggest_ok():
            return
        from ..i18n import current
        from ..pads import char_codes
        from ..wordpredict import context, context2, correction
        fix = correction(word, getattr(self, "recent_words", []), self.store.get("predict_anywhere_lang"),
                         "nl" if current() == "nl" else "en", context(before), self._mine(), context2(before))
        if not fix or fix == word:
            return
        typed_at = getattr(watch, "typed_at", None)
        start = end - len(word)
        if typed_at is None or typed_at[2] != end + len(sep) or watch._text(start, end + len(sep)) != word + sep:
            return                              # (something else was typed meanwhile, or the text is not as thought)
        typed = [char_codes(c) for c in fix + sep]
        if not all(typed):
            return                              # (a letter the keyboard cannot type: left as it is)
        from ..keynames import CODES
        n = len(word) + len(sep)
        self._press_keys([[CODES["backspace"]]] * n + typed)
        now = time.monotonic()
        self._fixed = dict(word=word, fix=fix, sep=sep, start=start, watch=watch, at=now,
                           quiet=now + FIX_KEYS_S * (n + len(typed)) + FIX_SETTLE_S)
        if self.suggest_strip is not None and self.suggest_strip.isVisible():
            self._suggest("", lambda: None)
        print("unhindered: autocorrect: a word was corrected", flush=True)     # (never which: nothing typed is logged)

    def _fix_key(self, backspace):
        """A key after an autocorrection: Backspace (right after, once its keys are out) may undo it; any other
        letter means it stays."""
        fixed = getattr(self, "_fixed", None)
        if fixed is None or time.monotonic() < fixed["quiet"]:
            return                              # (the correction's own keys)
        if backspace and time.monotonic() - fixed["at"] < UNDO_S:
            QTimer.singleShot(UNDO_CHECK_MS, self._undo_check)
        else:
            self._fixed = None

    def _undo_check(self):
        """Backspace was pressed after a correction: if it took away just what ended the word (the fix is now right
        before the cursor), the word goes back to what was typed, and it is not corrected again."""
        fixed, self._fixed = getattr(self, "_fixed", None), None
        if fixed is None:
            return
        fix, start = fixed["fix"], fixed["start"]
        got = fixed["watch"]._text(start, start + len(fix) + len(fixed["sep"]))
        if got is None or not got.startswith(fix) or got[len(fix):] == fixed["sep"]:
            return
        from ..keynames import CODES
        from ..pads import char_codes
        typed = [char_codes(c) for c in fixed["word"]]
        if all(typed):
            self._press_keys([[CODES["backspace"]]] * len(fix) + typed)
            self._kept_words.add(fixed["word"].lower())
            print("unhindered: autocorrect: put back as typed", flush=True)

    def _mine(self):
        """The person's own words (wordpredict.Personal) while "learn my words" is on, else None."""
        if not self.store.get("predict_learn"):
            return None
        if getattr(self, "my_words", None) is None:
            from ..system import config_dir
            from ..wordpredict import Personal
            self.my_words = Personal(config_dir() / MY_WORDS)
        return self.my_words

    def _save_my_words(self):
        mine = getattr(self, "my_words", None)
        if mine is not None:
            try:
                mine.save()
            except OSError as e:
                print("unhindered: my words could not be saved: %s" % e, flush=True)

    def _strip_moved(self, x, y):
        """The suggestions were dragged: from now on they show there."""
        self.store.set("suggest_pos", "%d,%d" % (x, y))
        self.store.set("suggest_place", "mine")

    def _pick_labels(self):
        """What picks each suggestion: the triggers of the "Pick a word suggestion" bindings (keys 1-5)."""
        return [self._pick_label(str(k)) for k in range(1, 9)]

    def _pick_label(self, keys):
        from ..bindings import describe
        return " / ".join(describe(b["trigger"]) for b in self.store.get("bindings")
                          if b["action"] == "pick_suggestion" and b.get("keys", "") == keys and b.get("enabled", True))

    def _suggesting(self, count):
        """How many suggestions show (0: none). The engine takes keys bound to picking a suggestion only while they
        show (Alt+1 or F1 keeps its own use at other times), watches those bindings also while tracking is off, and
        lights one when they are chosen with the head."""
        eng = getattr(self.runner, "engine", None) if self.runner is not None else None
        if eng is not None:
            eng.suggesting, eng.suggest_count = bool(count), count

    def pick_suggestion(self, k):
        """Type the rest of suggestion k (0-based) and a space; a correction replaces the word typed so far."""
        strip = self.suggest_strip
        partial = getattr(self, "suggest_for", ("", -1))[0]
        if strip is None or not 0 <= k < len(strip.words) or not (partial or getattr(self, "suggest_next", False)):
            return
        word = strip.words[k]
        if not self._still_there(partial):
            print("unhindered: word suggestion not typed: the program or the text changed", flush=True)
            self._suggest("", lambda: None)
            return
        if word.lower().startswith(partial.lower()):
            back, text = 0, word[len(partial):] + " "
        else:
            back, text = len(partial), word + " "
        strip.show_words([], None)
        self._suggesting(0)
        self.suggest_for = ("", -1)
        from ..keynames import CODES
        from ..pads import char_codes
        presses = [[CODES["backspace"]]] * back
        typed = [char_codes(c) for c in text]
        if all(typed):
            self._press_keys(presses + typed)
        else:                                   # (a letter the keyboard cannot type, such as é: pasted)
            if presses:
                self._press_keys(presses)
            self._dict_target = None
            self.write_text(text)

    def _still_there(self, partial):
        """Before a pick types anything (Backspaces for a correction, then letters): the program that had the
        keyboard still has it, and where the program reports its text, the text before the cursor still ends with
        the word typed. Typing into something else (a page outside the text field) can do harm: Backspace there may
        go back a page."""
        source, pid, focus, offset = getattr(self, "suggest_ctx", (None, None, None, -1))
        kt = getattr(self, "key_typing", None)
        if kt is not None and pid:
            now = kt.front()[0]
            if now and now != pid:
                return False
        if source == "atspi":
            w = self.predict_watch
            if w is None or focus is None or w.focus is None or w.focus[0] != focus[0] or offset < 0:
                return False                    # (the same program; the object may be new: Chrome makes one per key,
                                                # the text around the cursor below shows it is still the same word)
            holds = lambda at: at is not None and partial.lower() in (
                w._text(max(0, at - len(partial) - 1), at + 1) or "").lower()
            if holds(offset):
                return True
            # its text may have shifted since (a program printing in the same terminal): where is the cursor now? In a
            # terminal that keeps drawing, the keyboard decides: exactly this word typed since the last other key or
            # click (Backspace there takes away letters, nothing else)
            from ..system import is_terminal
            return holds(w.caret_offset()) or (kt is not None and is_terminal(kt.front()[1])
                                               and kt.state.text == partial)
        return source == "keys"

    def _echo_word(self, word):
        """Say a typed word (or letter) back: in the language whose word list has it, else the app's language."""
        from .. import speech
        from ..i18n import current
        from ..predict import known
        if self.speaker is None:
            self.speaker = speech.Speaker()
        langs = [lang for lang in ("nl", "en") if known(word, lang)]
        lang = langs[0] if len(langs) == 1 else ("nl" if current() == "nl" else "en")
        self.speaker.say(word, voice=speech.voice_for(lang, self.store.cfg), speed=self.store.get("read_speed"),
                         calm=len(word) == 1)
