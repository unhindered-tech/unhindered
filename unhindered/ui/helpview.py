"""The Help page (helppages.py): the menu's last entry, links between help pages, offline. F1 opens it at the help
for the page you were on."""
from pathlib import Path

from PySide6.QtCore import QTimer, QUrl, Qt
from PySide6.QtGui import QColor, QImage, QPalette, QTextDocument
from PySide6.QtWidgets import QFrame, QHBoxLayout, QPushButton, QTextBrowser, QVBoxLayout, QWidget

from .. import helppages
from ..i18n import current, tr
from . import theme

MARGIN = 40             # (px kept free beside a picture: the page's margins and the scroll bar)
STEP = 60               # (px the width must change by before the pictures are made again: not on every resize)


def look_picture(path):
    """A page picture in the app's look: the help pages name the dark one (.../dark/<page>.png); the light look shows
    .../light/<page>.png when there is one (high contrast: the dark ones)."""
    if theme.LOOK == "light" and "/dark/" in path.replace("\\", "/"):
        light = path.replace("/dark/", "/light/").replace("\\dark\\", "\\light\\")
        if Path(light).exists():
            return light
    return path


class Browser(QTextBrowser):
    """A text browser whose pictures are shown at the screen's own pixels, scaled down only to fit its width, made
    again when the window is resized."""

    def __init__(self):
        super().__init__()
        self._refit = QTimer(self, singleShot=True, interval=150)
        self._refit.timeout.connect(self._again)
        self._fitted = 0
        self._share = 0.0

    def loadResource(self, kind, url):
        if kind == QTextDocument.ImageResource:
            path = url.toLocalFile() if url.isLocalFile() else self.source().resolved(url).toLocalFile()
            img = QImage(look_picture(path))
            self._fitted = self.viewport().width()
            if not img.isNull():
                # one picture pixel on one screen pixel: a desktop scaled to 115 dpi has 1.2 screen pixels per Qt
                # pixel, and Qt would stretch the picture by that (blurry text). Narrower than the window: scaled
                # down once, smoothly, to the screen pixels there are.
                ratio = self.devicePixelRatioF()
                width = round(max(self._fitted - MARGIN, 200) * ratio)
                if img.width() > width:
                    img = img.scaledToWidth(width, Qt.SmoothTransformation)
                img.setDevicePixelRatio(ratio)
                return img
        return super().loadResource(kind, url)

    def resizeEvent(self, e):
        bar = self.verticalScrollBar()
        if not self._refit.isActive():          # (the reading place before this resize reflows the text)
            self._share = bar.value() / bar.maximum() if bar.maximum() else 0.0
        super().resizeEvent(e)
        if not self.source().isEmpty() and abs(self.viewport().width() - self._fitted) > STEP:
            self._refit.start()

    def _again(self):
        """The pictures made again for a new width, the reading place kept (a reload starts at the top)."""
        bar = self.verticalScrollBar()
        share = self._share
        self._fitted = self.viewport().width()
        self.reload()
        QTimer.singleShot(0, lambda: bar.setValue(round(share * bar.maximum())))     # (once laid out again)


class HelpPage(QWidget):
    """The Help page (the menu's last entry): a title, the help text, which scrolls by itself (no page scroll
    area around it: two scroll bars in one another made it jump), Back and All help pages."""

    def __init__(self, store=None, app=None):
        super().__init__()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(28, 22, 28, 20)
        lay.setSpacing(12)
        self.text = Browser()
        self.text.setOpenExternalLinks(False)
        self.text.setOpenLinks(True)            # (links to other help pages open here; nothing leaves the computer)
        self.text.setAccessibleName(tr("Help"))
        self.text.setFrameShape(QFrame.NoFrame)
        self.text.document().setDocumentMargin(14)
        lay.addWidget(self.text, 1)
        row = QHBoxLayout()
        back = QPushButton(tr("Back"))
        back.clicked.connect(self.text.backward)
        self.text.backwardAvailable.connect(back.setEnabled)
        back.setEnabled(False)
        index = QPushButton(tr("All help pages"))
        index.clicked.connect(lambda: self.show_page(None))
        row.addWidget(back)
        row.addWidget(index)
        row.addStretch(1)
        lay.addLayout(row)
        self.text.anchorClicked.connect(self._anchor)
        self._look = theme.LOOK
        self._links()
        self.show_page(None)

    def _links(self):
        """Links in the look's accent colour (the pages are HTML: their links follow the document's style, not the
        palette; Qt's default blue is unreadable on the dark look)."""
        self.text.document().setDefaultStyleSheet("a { color: %s; }" % theme.ACCENT)

    def showEvent(self, e):
        super().showEvent(e)
        if self._look != theme.LOOK:            # (the look changed since: its pictures)
            self._look = theme.LOOK
            self._links()
            if not self.text.source().isEmpty():
                self.text.reload()
        pal = self.text.palette()               # links in the look's accent colour (Qt's default blue is unreadable
        for role in (QPalette.Link, QPalette.LinkVisited):     # on the dark look); asked when shown: looks change
            pal.setColor(role, QColor(theme.ACCENT))
        self.text.setPalette(pal)

    def _anchor(self, url):
        if url.scheme() not in ("", "file"):    # (a web address: not followed from the help)
            self.text.setSource(self.text.source())

    def show_page(self, page):
        """The help for a page (its internal name; None = the overview)."""
        p = helppages.path(page, current())
        if p is None:
            self.text.setPlainText(tr("No help for this page yet."))
        else:
            self.text.setSource(QUrl.fromLocalFile(str(p)))
            self.text.verticalScrollBar().setValue(0)
