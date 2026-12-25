"""Features page and the setup wizard. The page has two sections: the person's abilities and the unhindered features.
At the first start a wizard tests the person's abilities and enables the features that make sense; a manual override is
always possible. abilities.py has the lists and the rules."""
import tempfile
import time
from pathlib import Path

import numpy as np
from PySide6.QtWidgets import QComboBox, QDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from .. import abilities as ab
from ..i18n import tr
from . import theme
from .widgets import Page, lab, lab_tag, label

ANSWER_TEXT = {"": "not tested yet", "yes": "yes", "partly": "partly", "no": "no"}


class FeaturesPage(Page):
    def __init__(self, store, app=None):
        super().__init__("Features", "What you can do, and which parts of the app are on. Parts you switch off "
                                     "leave the menu; you can always change it here.")
        self.store, self.app = store, app
        from .. import session
        lim = session.limits()
        if lim:                                 # (Wayland: say what cannot work here, and the way out)
            c = self.card("On this desktop (Wayland)", "These parts cannot work in this desktop session.")
            for _, what, why in lim:            # (each: what, then why under it; long names need the full width)
                name = label(tr(what), wrap=True)
                name.setStyleSheet("font-weight: 600;")
                c.wide(name)
                c.wide(label(tr(why), "help", wrap=True))
            c.wide(label(tr("All of them work in \"Ubuntu on Xorg\": log out, click the gear at the bottom right of "
                            "the login screen and choose it."), "help", wrap=True))
            self.limits_card = c
        c = self.card("My abilities", "Set here (or tested by the setup wizard). Not set = everything stays on.")
        b = QPushButton(tr("Run the setup wizard"))
        b.setObjectName("primary")
        b.clicked.connect(lambda: app and app.wizard_open())
        row = QWidget()
        h = QHBoxLayout(row)
        h.setContentsMargins(0, 0, 0, 0)
        h.addWidget(b)
        h.addWidget(lab_tag())
        h.addStretch(1)
        c.wide(row)
        lab(store, row)
        self.ab_boxes = {}
        for key, (shown, _) in ab.ABILITIES.items():
            box = QComboBox()
            for v in ("", "yes", "partly", "no"):
                box.addItem(tr(ANSWER_TEXT[v]), v)
            box.currentIndexChanged.connect(lambda _, key=key, box=box: self._set_ability(key, box.currentData()))
            c.add(tr(shown), box)
            self.ab_boxes[key] = box
        c = self.card("Unhindered features", "Automatic = on unless you can't do any of what it needs. Off: its page "
                      "leaves the menu and it does not run (hand gestures off: no hand recognition at all; voice off: "
                      "the microphone stays closed; the head pointer and face expressions both off: no face tracking at all).")
        self.f_boxes = {}
        for key, (shown, _, _) in ab.FEATURES.items():
            box = QComboBox()
            box.currentIndexChanged.connect(lambda _, key=key, box=box: self._set_feature(key, box.currentData()))
            c.add(tr(shown), box)
            self.f_boxes[key] = box
            if key == "hands":                  # (how many hands, right under hand gestures: it is about them)
                from .widgets import combo
                self.hand_count = combo(store, c, "hand_count", "Hands to look for",
                                        [(1, "one (faster)"), (2, "two (slower)")],
                                        "two lets left- and right-hand gestures work at the same time; each frame "
                                        "takes ~70% longer", kind=int)
        store.changed.connect(lambda k: self._fill() if k in ("abilities", "features", "*") else None)
        self._fill()

    def _fill(self):
        have, over = ab.abilities(self.store.cfg), ab.overrides(self.store.cfg)
        self.hand_count.setEnabled(ab.enabled(self.store.cfg, "hands"))
        for key, box in self.ab_boxes.items():
            box.blockSignals(True)
            box.setCurrentIndex(max(box.findData(have.get(key, "")), 0))
            box.blockSignals(False)
        for key, box in self.f_boxes.items():
            box.blockSignals(True)
            box.clear()
            auto = ab.automatic(self.store.cfg, key)
            box.addItem(tr("automatic (on)") if auto else tr("automatic (off)"), "")
            box.addItem(tr("on"), "on")
            box.addItem(tr("off"), "off")
            box.setCurrentIndex(max(box.findData(over.get(key, "")), 0))
            box.blockSignals(False)

    def _set_ability(self, key, value):
        have = ab.abilities(self.store.cfg)
        if value:
            have[key] = value
        else:
            have.pop(key, None)
        self.store.set("abilities", ab.dump(have))

    def _set_feature(self, key, value):
        over = ab.overrides(self.store.cfg)
        if value:
            over[key] = value
        else:
            over.pop(key, None)
        self.store.set("features", ab.dump(over))


class Wizard(QDialog):
    """Setup without clicking: the person picks their own input for YES and for NO (a sound, a facial expression or a
    hand gesture), a slow head range of motion gives a rough calibration, and every step times out so nobody gets
    stuck on something they cannot do. Steps:
    1. head: move it around slowly for HEAD_S (timed, nothing triggers): the range -> head abilities, and a rough first
       calibration when there is none yet;
    2. YES: any input (sound, expression, hand gesture, nod/shake), then once more to confirm;
    3. NO: the same, different from YES;
    4. show: everything else you can do, for SHOW_S: what is seen (expressions, hands left/right, sounds);
    5. summary: answered with YES / NO (or the buttons). Every step times out and goes on; the buttons always work.
    The microphone is open only during the wizard's steps (sounds stay in memory)."""
    HEAD_S, ASK_S, SHOW_S, HOLD_S = 15.0, 25.0, 20.0, 0.3

    def __init__(self, app, store):
        super().__init__(app)
        self.app, self.store = app, store
        self.setWindowTitle(tr("Setup: what can you do?"))
        self.setMinimumWidth(620)
        v = QVBoxLayout(self)
        self.count = QLabel()
        self.count.setObjectName("faint")
        v.addWidget(self.count)
        self.ask = QLabel()
        self.ask.setWordWrap(True)
        self.ask.setStyleSheet("font-size: 15pt")
        v.addWidget(self.ask)
        self.state = QLabel()
        self.state.setWordWrap(True)
        self.state.setMinimumHeight(70)
        v.addWidget(self.state)
        from PySide6.QtWidgets import QProgressBar
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(6)
        v.addWidget(self.bar)
        row = QHBoxLayout()
        self.buttons = {}
        for key, text in (("yes", "Yes"), ("no", "No"), ("next", "Skip this step")):
            b = QPushButton(tr(text))
            b.clicked.connect(lambda _=False, key=key: self._button(key))
            row.addWidget(b)
            self.buttons[key] = b
        v.addLayout(row)
        self.camera_note = QLabel()             # the camera does not work: what that means here, and a way out
        self.camera_note.setWordWrap(True)
        self.camera_note.setStyleSheet("color: %s" % theme.WARN)
        self.camera_note.hide()
        v.addWidget(self.camera_note)
        self.camera_button = QPushButton(tr("Choose another camera"))
        self.camera_button.clicked.connect(lambda: self.app.open_page("General"))
        self.camera_button.hide()
        v.addWidget(self.camera_button)
        self.no_camera = None
        self.listener = None
        try:                                    # the microphone, for sounds (only while the wizard runs)
            from ..voice import Commands, Listener
            self.listener = Listener(commands=Commands(path=Path(tempfile.mkdtemp())),
                                     device=store.get("voice_device") or None)
            self.listener.start()
            self.listener.record(1)
        except Exception as e:                  # no microphone: sounds just are not offered
            print("unhindered: wizard microphone:", e)
            self.listener = None
        self.found = {"head": [], "seen": set(), "sides": set(), "sound": False}
        self.yes = self.no = None
        self.since, self.fired = {}, set()
        self.step = None
        self._go("head")

    # --- inputs ------------------------------------------------------------------------------------------------
    def _inputs(self, snap, now):
        """New inputs since the last call: ("gesture", name) once it was shown HOLD_S (again only after it went
        away), ("sound", features) for each sound."""
        out = []
        names = set()
        if snap is not None:
            names = {n for n in (snap.seen or ()) if n in GESTURE_NAMES}
            names |= {n for n in ((snap.live or {}).get("triggers") or ()) if n in ("Nod", "Shake")}
            for hd in snap.hands or ():
                if hd.get("side"):
                    self.found["sides"].add(hd["side"])
        for n in list(self.since):
            if n not in names:
                self.since.pop(n)
                self.fired.discard(n)
        for n in names:
            t0 = self.since.setdefault(n, now)
            if now - t0 >= self.HOLD_S and n not in self.fired:
                self.fired.add(n)
                out.append(("gesture", n))
        lis = self.listener
        if lis is not None and lis.taken is not None:
            feats = lis.taken[0][0]
            lis.record(1)
            out.append(("sound", feats))
        for kind, x in out:
            if kind == "sound":
                self.found["sound"] = True
            else:
                self.found["seen"].add(x)
        return out

    @staticmethod
    def same(a, b):
        if a is None or b is None or a[0] != b[0]:
            return False
        if a[0] == "gesture":
            return a[1] == b[1]
        from ..voice import match_feats, mdist
        return mdist(match_feats(a[1]), match_feats(b[1])) <= SOUND_SAME

    @staticmethod
    def name_of(inp):
        from ..bindings import describe
        return tr("a sound") if inp[0] == "sound" else describe(inp[1])

    # --- steps ------------------------------------------------------------------------------------------------
    def _go(self, step):
        self.step, self.t0, self.first = step, time.monotonic(), None
        self.state.setStyleSheet("")
        n = {"head": 1, "yes": 2, "no": 3, "show": 4, "summary": 5}[step]
        self.count.setText(tr("Step %d of %d") % (n, 5))
        self.buttons["yes"].setVisible(step == "summary")
        self.buttons["no"].setVisible(step == "summary")
        self.buttons["next"].setVisible(step != "summary")
        if step == "head":
            self.ask.setText(tr("Move your head around slowly, as far as is comfortable: left, right, up and down. "
                                "Take your time."))
        elif step == "yes":
            self.ask.setText(tr("Give me an input I can use for YES. Anything you can do: a sound (say \"yes\", click "
                                "your tongue), a face expression (raise your eyebrows, smile) or a hand gesture (rock, "
                                "peace, a number of fingers), or nod."))
        elif step == "no":
            self.ask.setText(tr("Now an input for NO, different from your YES (for example shake your head, or "
                                "another sound or expression)."))
        elif step == "show":
            self.ask.setText(tr("Show me what else you can do: face expressions, hand gestures with each hand, sounds. "
                                "Anything is fine, also nothing."))
        else:
            self._summary()
        if step != "summary":
            self._fit()

    def camera_failed(self, why):
        """The camera could not be opened: the steps that need it are skipped; sounds still work."""
        self.no_camera = why
        self.camera_note.setText(tr("The camera does not work right now: %s. The steps that need it are skipped; "
                                    "sounds can still be your YES and NO.") % why)
        self.camera_note.show()
        self.camera_button.show()
        self.found["head"] = []
        if self.step == "head":
            self._next()
        self._fit()

    def _fit(self):
        """Grow with the text (the summary is longer than the questions)."""
        self.ask.setMinimumHeight(self.ask.heightForWidth(max(self.ask.width(), 560)))
        self.adjustSize()

    def _button(self, key):
        if self.step == "summary":
            self._finish(key == "yes")
        else:
            self._next()

    def _next(self):
        self._go({"head": "yes", "yes": "no", "no": "show", "show": "summary"}[self.step])

    def live(self, snap):
        now = time.monotonic()
        limit = {"head": self.HEAD_S, "yes": self.ASK_S, "no": self.ASK_S, "show": self.SHOW_S}.get(self.step)
        self.bar.setRange(0, 100)
        self.bar.setValue(int(100 * min((now - self.t0) / limit, 1.0)) if limit else 100)
        new = self._inputs(snap, now)
        if self.step == "head":
            eng = self.app.runner.engine if self.app.runner is not None else None
            raw = eng.raw_head if eng is not None else None
            if raw is not None:
                self.found["head"].append((now - self.t0, raw[0], raw[1]))
            yaw, pitch = self._ranges()
            self.state.setText(tr("Left/right: %.0f°, up/down: %.0f°") % (yaw, pitch) if self.found["head"]
                               else tr("No face seen yet: is the camera on and uncovered?"))
            if now - self.t0 >= self.HEAD_S:
                self._next()
        elif self.step in ("yes", "no"):
            for inp in new:
                if self.step == "no" and self.same(inp, self.yes):
                    self.state.setText(tr("That is your YES. Something else for NO, please."))
                    continue
                if self.first is not None and self.same(inp, self.first):
                    setattr(self, self.step, inp)
                    self.state.setText("✓ " + (tr("YES = %s") if self.step == "yes" else tr("NO = %s")) % self.name_of(inp))
                    self.state.setStyleSheet("color: %s; font-weight: 600" % theme.OK)
                    self.t0 = now - limit + 1.2         # a moment to read it, then on
                    break
                self.first = inp
                self.state.setText(tr("Got %s. Once more to confirm.") % self.name_of(inp))
            if now - self.t0 >= limit:
                self._next()
        elif self.step == "show":
            seen = sorted(self.found["seen"])
            self.state.setText(tr("Seen so far: %s") % (", ".join(self.name_of(("gesture", n)) for n in seen)
                                                        + (", " + tr("sounds") if self.found["sound"] else "")
                                                        if seen or self.found["sound"] else tr("nothing yet")))
            if now - self.t0 >= self.SHOW_S:
                self._next()
        elif self.step == "summary":
            for inp in new:
                if self.same(inp, self.yes):
                    self._finish(True)
                    return
                if self.same(inp, self.no):
                    self._finish(False)
                    return

    def _ranges(self):
        h = self.found["head"]
        if len(h) < 10:
            return 0.0, 0.0
        y, p = np.array([x[1] for x in h]), np.array([x[2] for x in h])
        return float(np.percentile(y, 95) - np.percentile(y, 5)), float(np.percentile(p, 95) - np.percentile(p, 5))

    def _result(self):
        """-> (abilities, hand_count or None, a rough calibration or None)."""
        yaw, pitch = self._ranges()
        seen = self.found["seen"]
        used = {i[1] for i in (self.yes, self.no) if i is not None and i[0] == "gesture"}    # (a sound: its features)
        has = lambda names: any(n in seen or n in used for n in names)
        res = {"head_turn": "yes" if yaw >= HEAD_MIN else "no", "head_nod": "yes" if pitch >= HEAD_MIN else "no",
               "brows": "yes" if has(("Brows_Up",)) else None,
               "mouth": "yes" if has(("Smile", "Kiss", "Mouth_Left", "Mouth_Right")) else None,
               "eyes": "yes" if has(("Wink_Left", "Wink_Right")) else None,
               "left_hand": "yes" if "Left" in self.found["sides"] else None,
               "right_hand": "yes" if "Right" in self.found["sides"] else None,
               "sounds": "yes" if self.found["sound"] or (self.yes and self.yes[0] == "sound")
               or (self.no and self.no[0] == "sound") else None}
        if not self.found["head"]:                  # no face at all: say nothing about the head
            res["head_turn"] = res["head_nod"] = None
        hands = 2 if {"Left", "Right"} <= self.found["sides"] else 1 if self.found["sides"] else None
        cal = None
        from ..config import load_calibration
        if load_calibration().get("centre_yaw") is None and (yaw >= HEAD_MIN or pitch >= HEAD_MIN):
            h = self.found["head"]
            ys, ps = np.array([x[1] for x in h]), np.array([x[2] for x in h])
            # centre = the middle of the range moved (people start moving at once, so not where it began; like the
            # "centre of my range of motion" option)
            cy = float(np.percentile(ys, 5) + np.percentile(ys, 95)) / 2
            cp = float(np.percentile(ps, 5) + np.percentile(ps, 95)) / 2
            cal = dict(centre_yaw=cy, centre_pitch=cp,
                       left=min(float(np.percentile(ys, 5)) - cy, -2.0) * COMFORT,
                       right=max(float(np.percentile(ys, 95)) - cy, 2.0) * COMFORT,
                       down=min(float(np.percentile(ps, 5)) - cp, -2.0) * COMFORT,
                       up=max(float(np.percentile(ps, 95)) - cp, 2.0) * COMFORT)
        return res, hands, cal

    def _summary(self):
        res, hands, cal = self._result()
        shown = {k: tr(ab.ABILITIES[k][0]) for k in ab.ABILITIES}
        can = [shown[k] for k, v in res.items() if v == "yes"]
        cannot = [shown[k] for k, v in res.items() if v == "no"]
        lines = [tr("Works: %s") % (", ".join(can) or tr("nothing seen"))]
        if cannot:
            lines.append(tr("Not seen: %s") % ", ".join(cannot))
        if hands:
            lines.append(tr("Hands: look for %d") % hands)
        if cal:
            lines.append(tr("A first rough calibration from your head movement (calibrate properly later)."))
        lines.append(tr("Use this? Give your YES or NO (or press a button)."))
        self.ask.setText("\n".join(lines))
        self._fit()
        self.state.setText((tr("YES = %s, NO = %s") % (self.name_of(self.yes), self.name_of(self.no)))
                           if self.yes and self.no else "")

    def _finish(self, use):
        if use:
            res, hands, cal = self._result()
            have = ab.abilities(self.store.cfg)
            have.update({k: v for k, v in res.items() if v})
            self.store.set("abilities", ab.dump(have))
            if hands:
                self.store.set("hand_count", hands)
            if cal:
                from ..config import load_calibration, save_calibration
                save_calibration(dict(load_calibration(), **cal))
                self.app.store.reload()
        self.store.set("wizard_done", True)
        self.done(QDialog.Accepted if use else QDialog.Rejected)

    def done(self, r):
        if self.listener is not None:
            self.listener.stop()
            self.listener = None
        super().done(r)


HEAD_MIN = 4.0          # degrees of range (5..95%) that count as "can move the head that way"
COMFORT = 0.8           # the rough calibration uses this share of the range moved (the edges are a strain)
SOUND_SAME = 1.9        # two sounds this close (voice.mdist) count as the same input (own takes measured 0.76-1.9)


def _gesture_names():
    from ..gesturenames import FACE, GESTURES, HAND_EXTRA
    return set(FACE) | set(GESTURES) | set(HAND_EXTRA) - {"Fingers_0"}


GESTURE_NAMES = _gesture_names()
