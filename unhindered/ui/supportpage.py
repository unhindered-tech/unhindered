"""Charity page: ways to contribute (make a training recording, give feedback or suggestions, donate, or give old
hardware, securely wiped and donated to hospitals, schools or other projects; never sold without permission) and why the app is free. The app itself sends
nothing: links open in the browser (started outside the app's network lock, launch.py), a recording is exported to a
file the person sends themselves.
"""
import json
import shlex
import zipfile
from pathlib import Path

from PySide6.QtWidgets import QApplication, QDialog, QDialogButtonBox, QFileDialog, QHBoxLayout, QListWidget, QListWidgetItem, QMessageBox, QPushButton, QWidget

from PySide6.QtCore import Qt

from ..i18n import tr
from .widgets import Page, label

# the project's own links: filled in by the author (None = the button says "link to be added")
CONTACT = "nolimits@unhindered.tech"     # the project's address (feedback, old hardware)
LINKS = {"donate": "https://ko-fi.com/unhinderedtech",
         "feedback": "mailto:%s?subject=unhindered%%20feedback" % CONTACT,
         "hardware": "mailto:%s?subject=unhindered%%20hardware%%20offer" % CONTACT,
         "code": "https://github.com/unhindered-tech/unhindered",     # (the project's repository)
         "problem": "https://github.com/unhindered-tech/unhindered/issues",
         "site": "https://unhindered.tech"}


WEB_MAIL = ("https://mail.google.com/mail/?view=cm&fs=1&to={to}&su={subject}",        # (Gmail, Outlook.com)
            "https://outlook.live.com/mail/0/deeplink/compose?to={to}&subject={subject}")
BITCOIN = "bc1q64vl24emg8h86lqgffxuuug0syd5655w0jsphj"
PRIVATE_META = ("config", "note", "git")       # left out of an exported recording's meta.json


def consent(parent):
    """Before exporting recordings to share: explains that no images are included, only face points and gesture data,
    and asks for confirmation of 18+ or a parent's/guardian's consent. -> True when confirmed."""
    from PySide6.QtWidgets import QCheckBox, QDialog, QDialogButtonBox, QVBoxLayout
    dlg = QDialog(parent)
    dlg.setWindowTitle(tr("Share training recordings"))
    v = QVBoxLayout(dlg)
    for text in ("What is in the file: per camera frame the positions of 478 dots on your face, scores for your "
                 "expressions (like how far the mouth is open), your head angles, and which cue was shown. Also your "
                 "answers about how you sat and your head calibration.",
                 "What is NOT in it: no pictures or video of you, no sound, no name, no settings of your own and no "
                 "notes. The app sends nothing: you decide who gets the file.",
                 "How it is used: shared recordings are studied with the help of AI tools such as Claude Code, "
                 "with training on your data switched off. The AI provider keeps what it was shown for 30 days by "
                 "default, then deletes it.",
                 "The dots still describe the shape of your face and how it moves, so treat the file as personal "
                 "data and share it only with someone you trust."):
        v.addWidget(label(text, None, wrap=True))
    box = QCheckBox(tr("I am 18 or older, or my parent or guardian agrees to sharing these recordings."))
    v.addWidget(box)
    buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
    ok = buttons.button(QDialogButtonBox.Ok)
    ok.setText(tr("Export"))
    ok.setEnabled(False)
    box.toggled.connect(ok.setEnabled)
    buttons.accepted.connect(dlg.accept)
    buttons.rejected.connect(dlg.reject)
    v.addWidget(buttons)
    dlg.setMinimumWidth(560)
    return dlg.exec() == QDialog.Accepted and box.isChecked()


class SupportPage(Page):
    def __init__(self, store, app=None):
        super().__init__("Charity", "This app is free, offline and yours. Here is how you can help it grow.")
        self.store, self.app = store, app
        c = self.card("Why this app is free")
        c.wide(label('For gamers, this app makes playing more fun. For disabled people, it can be a digital wheelchair.', None, wrap=True))
        c.wide(label("A typical game costs about 10 to 90 euros. But if you are disabled and software like this is the only way you can use a computer, is it fair to pay 150 euros or more for it? I don't think so, and right now I am in a position to do something about it. So this app is free, forever, for everyone. No ads, no tracking, nothing to buy inside the app.", None, wrap=True))
        c.wide(label('If you are a gamer in full control of your body, please consider donating. Instead of asking 20 euros for a better gaming experience, I ask for a donation that makes the app better for disabled people.', None, wrap=True))
        c.wide(label('I build this with my own time and money, and I will keep going as long as I can. Every contribution helps, and help is not only money: code, code reviews, testing, training recordings and translations are all welcome.', None, wrap=True))
        c = self.card("Make a training recording", "Recordings of many faces, places and cameras make the gestures "
                      "work better for everyone. Make one on the Maps or Training page; then export it here "
                      "and send the file yourself if you want to share it.")
        row = QWidget()
        h = QHBoxLayout(row)
        h.setContentsMargins(0, 0, 0, 0)
        go = QPushButton(tr("Go to Maps (train gestures)"))
        go.clicked.connect(lambda: app and app.open_page("Maps"))
        h.addWidget(go)
        h.addStretch(1)
        c.wide(row)
        self.recs = QListWidget()
        self.recs.setSelectionMode(QListWidget.ExtendedSelection)
        self.recs.setMinimumHeight(160)
        c.wide(self.recs)
        row = QWidget()
        h = QHBoxLayout(row)
        h.setContentsMargins(0, 0, 0, 0)
        exp = QPushButton(tr("Export the selected recordings…"))
        exp.clicked.connect(self._export)
        h.addWidget(exp)
        again = QPushButton(tr("Refresh"))
        again.clicked.connect(self._fill)
        h.addWidget(again)
        h.addStretch(1)
        c.wide(row)
        c.wide(label("No pictures and no sound are ever stored or exported: only the dots on your face, your "
                     "expression and head movement data, and your answers about how you sat. Shared recordings are "
                     "studied with AI tools such as Claude Code, with training on your data off; the AI provider "
                     "keeps them for 30 days by default. Sharing needs you to be "
                     "18 or older, or the agreement of a parent or guardian.", "faint", wrap=True))
        for key, title, text, button in (
                ("feedback", "Feedback and suggestions", "What works, what doesn't, what you miss: every remark helps. "
                 "Feel free to reach out, but I am not great at writing back: I will try, just don't expect an answer "
                 "within a week.",
                 "Give feedback"),
                ("problem", "Something does not work", "Report it on GitHub, where others can see it too and add "
                 "what they found. Make a report on the General page first (Make a report…): it says which computer, "
                 "camera and versions, without your name or anything you typed; add it if you like.",
                 "Report a problem"),
                ("code", "Code, reviews, testing and translations", "Write code, review it, test the app on your own "
                 "computer and camera and report what breaks, or translate it into your language. Unhindered is free "
                 "software (GPL-3): the source code is on GitHub, under unhindered.tech.", "Open the code on GitHub"),
                ("donate", "Donate", "Money goes into hardware to develop and test with (webcams, older and newer "
                 "computers) and into the time to build it.", "Donate on Ko-fi"),
                ("hardware", "Old hardware", "Old webcams, laptops and computers lying around are useful for testing "
                 "(a 64-bit computer that runs Windows 10 or Linux, any webcam). They are securely wiped, used to test "
                 "the app, and afterwards donated to hospitals, schools or other projects that try to improve the world. "
                 "It is never sold, unless you explicitly allow it: then the money goes to Unhindered as a donation.",
                 "Offer hardware"),
                ("site", "unhindered.tech", "News, the latest version and how Unhindered came to be.",
                 "Open the website")):
            c = self.card(title, text)
            b = QPushButton(tr(button))
            if LINKS.get(key):
                b.setObjectName("primary")
                b.clicked.connect(lambda _=False, url=LINKS[key]: self._open(url))
            else:
                b.setEnabled(False)
                b.setToolTip(tr("link to be added"))
            row = QWidget()
            h = QHBoxLayout(row)
            h.setContentsMargins(0, 0, 0, 0)
            h.addWidget(b)
            if not LINKS.get(key):
                h.addWidget(label(tr("(link to be added)"), "faint"))
            elif LINKS[key].startswith("mailto:"):      # the address too, for someone without a mail program
                addr = label(CONTACT, None)
                addr.setTextInteractionFlags(Qt.TextSelectableByMouse)
                h.addWidget(addr)
            h.addStretch(1)
            c.wide(row)
            if key == "donate":
                c.wide(self._bitcoin())
        self._fill()

    def _bitcoin(self):
        """The Bitcoin address, selectable and with a Copy button (no wallet program is started)."""
        from .widgets import FlowLayout
        row = QWidget()
        h = FlowLayout(row)             # the Copy button goes under the address when the text is large
        h.setContentsMargins(0, 0, 0, 0)
        addr = label(tr("Bitcoin: %s") % BITCOIN, None)
        addr.setTextInteractionFlags(Qt.TextSelectableByMouse)
        addr.setAccessibleName(tr("Bitcoin address"))
        h.addWidget(addr)
        done = label("", "faint")
        copy = QPushButton(tr("Copy the Bitcoin address"))
        copy.clicked.connect(lambda: (QApplication.clipboard().setText(BITCOIN), done.setText(tr("copied ✓"))))
        h.addWidget(copy)
        h.addWidget(done)
        return row

    def _fill(self):
        from ..collect import SESSIONS
        self.recs.clear()
        for d in sorted(SESSIONS.glob("*"), reverse=True):
            try:
                meta = json.loads((d / "meta.json").read_text())
            except (OSError, ValueError):
                continue
            p = meta.get("posture") or {}
            it = QListWidgetItem("%s-%s-%s %s:%s   %s   %s" % (d.name[6:8], d.name[4:6], d.name[:4], d.name[9:11],
                                                              d.name[11:13], meta.get("protocol") or "",
                                                              ", ".join(x for x in (p.get("where"), p.get("light")) if x)))
            it.setData(256, str(d))
            self.recs.addItem(it)

    def _export(self):
        chosen = [Path(it.data(256)) for it in self.recs.selectedItems()]
        if not chosen:
            QMessageBox.information(self, tr("Export"), tr("Select one or more recordings first."))
            return
        if not consent(self):
            return
        path, _ = QFileDialog.getSaveFileName(self, tr("Export recordings"),
                                              str(Path.home() / "unhindered-recordings.zip"), "Zip (*.zip)")
        if not path:
            return
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
            for d in chosen:
                try:
                    meta = json.loads((d / "meta.json").read_text())
                except (OSError, ValueError):
                    continue
                for k in PRIVATE_META:              # settings (pad commands, program names) and the free note stay home
                    meta.pop(k, None)
                z.writestr("%s/meta.json" % d.name, json.dumps(meta, indent=1))
                if (d / "frames.npz").exists():
                    z.write(d / "frames.npz", "%s/frames.npz" % d.name)
        QMessageBox.information(self, tr("Export"), tr("Saved %d recording(s) to %s. Nothing was sent: share the file "
                                                       "yourself if you want to.") % (len(chosen), path))

    def _open(self, url):
        if url.startswith("mailto:"):           # (a mail link alone often does nothing: no mail program set up, or
            return MailChoice(self, url).open()  # a browser that has no mail site for it)
        from ..launch import run
        err = run("xdg-open " + url)            # the browser, started outside the app's network lock
        if err:
            QMessageBox.information(self, tr("Link"), "%s\n\n%s" % (url, err))


class MailChoice(QDialog):
    """Writing to the project: the address to copy, the mail program, or a web mail site in the browser (each opened
    outside the app's network lock; the app itself sends nothing)."""

    def __init__(self, parent, url):
        from urllib.parse import parse_qs, quote, urlsplit
        from PySide6.QtWidgets import QApplication, QVBoxLayout
        super().__init__(parent)
        self.setWindowTitle(tr("Write to us"))
        parts = urlsplit(url)
        to = parts.path
        subject = (parse_qs(parts.query).get("subject") or [""])[0]
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 16)
        lay.setSpacing(12)
        lay.addWidget(label(tr("Write to this address, with the program you use for mail:"), wrap=True))
        row = QHBoxLayout()
        addr = label(to, None)
        addr.setTextInteractionFlags(Qt.TextSelectableByMouse | Qt.TextSelectableByKeyboard)
        addr.setStyleSheet("font-size: 15px; font-weight: 600;")
        copy = QPushButton(tr("Copy the address"))
        self.copied = label("", "faint")
        copy.clicked.connect(lambda: (QApplication.clipboard().setText(to), self.copied.setText(tr("copied ✓"))))
        row.addWidget(addr)
        row.addWidget(copy)
        row.addWidget(self.copied)
        row.addStretch(1)
        lay.addLayout(row)
        lay.addWidget(label(tr("Or open it here:"), "faint"))
        buttons = QHBoxLayout()
        self.urls = [(tr("Open my mail program"), url)] + [
            (name, web.format(to=quote(to), subject=quote(subject)))
            for name, web in zip((tr("Write in Gmail"), tr("Write in Outlook.com")), WEB_MAIL)]
        for i, (name, link) in enumerate(self.urls):
            b = QPushButton(name)
            if i == 0:
                b.setObjectName("primary")
            b.clicked.connect(lambda _=False, link=link: self._go(link))
            buttons.addWidget(b)
        buttons.addStretch(1)
        lay.addLayout(buttons)
        lay.addWidget(label(tr("If nothing opens, copy the address: any mail program or web mail works."), "faint",
                            wrap=True))
        bb = QDialogButtonBox()
        bb.addButton(tr("Close"), QDialogButtonBox.RejectRole)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def _go(self, link):
        from ..launch import run
        err = run("xdg-open " + shlex.quote(link))
        if err:
            QMessageBox.information(self, tr("Link"), "%s\n\n%s" % (link, err))
