"""Text from the screen, read aloud or copied (OCR, ocr.py): the paragraph under the pointer, a part of the screen
picked by dragging (or clicking two corners: no button needs to be held), or the whole screen.

The screen picture stays in memory: it is handed to Tesseract through its input and dropped after; only the number
of words found goes to the log, never the text."""
import threading

import numpy as np
from PySide6.QtCore import QObject, QPoint, QRect, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QGuiApplication, QImage, QPainter, QPen
from PySide6.QtWidgets import QWidget

from ..i18n import tr
from . import theme
from .pointer import pos as pointer_pos    # (the head pointer's place on Wayland)

AT_POINTER = ("", "sentence", "word")   # the paragraph / sentence / word under the pointer
WHAT = AT_POINTER + ("region", "screen")    # ... / a part you pick / the whole screen
MIN_DRAG = 12                           # a drag shorter than this is a click: then the second click ends the part


def grab(screen=None):
    """(picture BGR, screen, its top-left in logical pixels, device pixel ratio) of the screen under the pointer;
    None when the screen cannot be read (Wayland without a portal gives an empty picture)."""
    from ..system import wayland
    screen = screen or QGuiApplication.screenAt(pointer_pos()) or QGuiApplication.primaryScreen()
    on_wayland = wayland()
    pix = None if on_wayland else screen.grabWindow(0)  # (Wayland: Qt's grab is empty, or black through Xwayland)
    ratio = pix.devicePixelRatio() if pix is not None else 1.0
    if pix is None or pix.isNull() or pix.width() < 2:
        if not on_wayland:
            return None
        from .. import portal                   # Wayland: the desktop's screenshot portal (asks the person once)
        img, why = portal.screenshot()
        if img is None:
            print("unhindered: the screen cannot be read: %s" % why, flush=True)
            return None
        screen = QGuiApplication.primaryScreen()
        ratio = img.width() / max(screen.virtualGeometry().width(), 1)
        img = img.convertToFormat(QImage.Format_RGB888)
    else:
        img = pix.toImage().convertToFormat(QImage.Format_RGB888)
    w, h = img.width(), img.height()
    a = np.frombuffer(img.constBits(), np.uint8).reshape(h, img.bytesPerLine())[:, :w * 3].reshape(h, w, 3)
    bgr = a[:, :, ::-1].copy()
    if not bgr.any():                       # all black: not allowed to read the screen
        return None
    return bgr, screen, screen.geometry().topLeft(), ratio


class RegionPicker(QWidget):
    """The frozen screen, dimmed; drag across the part to read (or click its two corners). By keyboard: an arrow key
    puts a box in the middle, arrows move it, Shift + arrows change its size (Alt: small steps), Enter reads it.
    Esc or the right button: cancel. done(QRect in the picture's pixels) or done(None)."""
    STEP, FINE = 40, 5
    done = Signal(object)

    def __init__(self, bgr, screen, ratio):
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.setAttribute(Qt.WA_DeleteOnClose)
        rgb = np.ascontiguousarray(bgr[:, :, ::-1])
        self.image = QImage(rgb.data, rgb.shape[1], rgb.shape[0], rgb.strides[0], QImage.Format_RGB888).copy()
        self.image.setDevicePixelRatio(ratio)
        self.ratio, self.start, self.end, self.clicked_once = ratio, None, None, False
        self.setCursor(Qt.CrossCursor)
        self.setGeometry(screen.geometry())
        self._finished = False

    def paintEvent(self, _):
        p = QPainter(self)
        p.drawImage(0, 0, self.image)
        p.fillRect(self.rect(), QColor(0, 0, 0, 110))
        r = self._rect()
        if r is not None:
            src = QRect(int(r.x() * self.ratio), int(r.y() * self.ratio), int(r.width() * self.ratio),
                        int(r.height() * self.ratio))
            p.drawImage(r, self.image, src)
            p.setPen(QPen(QColor(theme.ACCENT), 2))
            p.drawRect(r)
        f = p.font()                            # the instruction in a dark label at the bottom
        f.setPixelSize(20)
        p.setFont(f)
        text = self.instruction()
        wide = min(self.width() - 80, 900)         # (wrapped on narrow screens)
        box = p.fontMetrics().boundingRect(QRect(0, 0, wide, 400), Qt.TextWordWrap | Qt.AlignCenter, text)
        box = box.adjusted(-18, -10, 18, 10)
        box.moveCenter(QPoint(self.width() // 2, self.height() - box.height() // 2 - 40))
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(20, 22, 26, 230))
        p.drawRoundedRect(box, 10, 10)
        p.setPen(QColor(255, 255, 255))
        p.drawText(box.adjusted(18, 10, -18, -10), Qt.TextWordWrap | Qt.AlignCenter, text)
        p.end()

    @staticmethod
    def instruction():
        return tr("Drag across the text to read, or click its two corners. Keyboard: arrows move a box, Shift + arrows "
                  "size it, Enter reads it. Esc: cancel.")

    def showEvent(self, e):
        super().showEvent(e)
        from .badge import announce
        announce(self, self.instruction())

    def _rect(self):
        if self.start is None or self.end is None:
            return None
        return QRect(self.start, self.end).normalized()

    def mousePressEvent(self, e):
        if e.button() == Qt.RightButton:
            self._finish(None)
            return
        if not self.clicked_once:
            self.start = self.end = e.position().toPoint()
        self.update()

    def mouseMoveEvent(self, e):
        if self.start is not None:
            self.end = e.position().toPoint()
            self.update()

    def mouseReleaseEvent(self, e):
        if e.button() != Qt.LeftButton or self.start is None:
            return
        self.end = e.position().toPoint()
        moved = (self.end - self.start).manhattanLength()
        if moved < MIN_DRAG and not self.clicked_once:
            self.clicked_once = True            # a click: the next click is the other corner
            self.setMouseTracking(True)
            return
        r = self._rect()
        self._finish(QRect(int(r.x() * self.ratio), int(r.y() * self.ratio), int(r.width() * self.ratio),
                           int(r.height() * self.ratio)) if r is not None and r.width() > 4 and r.height() > 4 else None)

    def keyPressEvent(self, e):
        k = e.key()
        if k == Qt.Key_Escape:
            self._finish(None)
            return
        moves = {Qt.Key_Left: (-1, 0), Qt.Key_Right: (1, 0), Qt.Key_Up: (0, -1), Qt.Key_Down: (0, 1)}
        if k in moves:
            if self._rect() is None:                # the first key: a box in the middle
                c = self.rect().center()
                self.start, self.end = c - QPoint(200, 60), c + QPoint(200, 60)
            else:
                step = self.FINE if e.modifiers() & Qt.AltModifier else self.STEP
                dx, dy = moves[k][0] * step, moves[k][1] * step
                r = self._rect()
                if e.modifiers() & Qt.ShiftModifier:            # the size (at least a small box)
                    r.setWidth(max(20, r.width() + dx))
                    r.setHeight(max(20, r.height() + dy))
                else:
                    r.translate(dx, dy)
                r = r.intersected(self.rect())
                self.start, self.end = r.topLeft(), r.bottomRight()
            self.update()
        elif k in (Qt.Key_Return, Qt.Key_Enter) and self._rect() is not None:
            r = self._rect()
            self._finish(QRect(int(r.x() * self.ratio), int(r.y() * self.ratio), int(r.width() * self.ratio),
                               int(r.height() * self.ratio)))

    def _finish(self, rect):
        if not self._finished:
            self._finished = True
            self.done.emit(rect)
            self.close()


class Rest:
    """When the pointer rests on one spot: within REST_PX for `wait` seconds -> True once; it fires again only after
    the pointer moved more than REARM_PX from there (a resting head pointer does not repeat the same word)."""
    REST_PX, REARM_PX = 10, 25

    def __init__(self, wait=0.8):
        self.wait, self.anchor, self.since, self.fired = wait, None, None, None

    def __call__(self, pos, now):
        if self.fired is not None:
            if abs(pos[0] - self.fired[0]) + abs(pos[1] - self.fired[1]) <= self.REARM_PX:
                return False
            self.fired = None
        if self.anchor is None or abs(pos[0] - self.anchor[0]) > self.REST_PX \
                or abs(pos[1] - self.anchor[1]) > self.REST_PX:
            self.anchor, self.since = pos, now
            return False
        if now - self.since >= self.wait:
            self.fired, self.anchor = self.anchor, None
            return True
        return False


class HoverReader(QObject):
    """While on: the word (or sentence) the pointer rests on (Rest) is read aloud: read(), called in the window's thread."""
    TICK_MS = 100

    def __init__(self, read, wait=0.8):
        super().__init__()
        self.read, self.rest = read, Rest(wait)
        self.clock = None                       # (replaceable in checks)
        self.timer = QTimer(self, interval=self.TICK_MS)
        self.timer.timeout.connect(self.tick)

    def set_on(self, on, wait=None):
        if wait is not None:
            self.rest.wait = wait
        if on and not self.timer.isActive():
            self.rest = Rest(self.rest.wait)
            self.timer.start()
        elif not on:
            self.timer.stop()

    def tick(self):
        import time
        p = pointer_pos()
        if self.rest((p.x(), p.y()), self.clock() if self.clock else time.monotonic()):
            self.read()


class ScreenText(QObject):
    """Runs one "text from the screen" request at a time. result(kind, text) comes back in the window's thread
    (kind "read" or "copy"); failed(message) when it could not be done."""
    result = Signal(str, str)
    failed = Signal(str)
    busy_changed = Signal(bool)

    def __init__(self, window=None):
        super().__init__()
        self.window, self.busy, self.picker, self.kind = window, False, None, None

    def engine(self):
        """The OCR engine to use (the person's choice when installed, else the other), or None."""
        from .. import ocr
        store = getattr(self.window, "store", None)
        return ocr.engine_for(store.get("ocr_engine") if store is not None else "paddle")

    def start(self, kind, what=""):
        """kind "read" / "copy" / "hover" (read, quietly: the rested-on word); what "" (the paragraph under the
        pointer), "sentence" or "word" (the one there), "region" or "screen"."""
        if self.busy:
            return
        self.kind = kind
        if self.engine() is None:
            self.failed.emit(tr("Text from the screen needs an OCR engine: see the Reading & writing page."))
            return
        w = self.window
        if w is not None and w.isVisible() and w.isActiveWindow() and what not in AT_POINTER:
            w.showMinimized()                   # (our own window is not what to read: out of the way first)
            QTimer.singleShot(400, lambda: self._grabbed(kind, what))
            return
        self._grabbed(kind, what)

    def _grabbed(self, kind, what):
        got = grab()
        if got is None:
            self.failed.emit(tr("The screen could not be read (on Wayland this is not possible yet)."))
            return
        bgr, screen, top_left, ratio = got
        if what == "region":
            self.picker = RegionPicker(bgr, screen, ratio)
            self.picker.done.connect(lambda r: self._picked(kind, bgr, r))
            self.picker.show()
            self.picker.activateWindow()
            return
        point = None
        if what in AT_POINTER:
            pos = pointer_pos() - top_left
            point = (pos.x() * ratio, pos.y() * ratio)
        if what in ("word", "sentence"):        # only a strip around the pointer: quicker than the whole screen
            from ..ocr import SENTENCE_H, WORD_STRIP
            sw, sh = (int(v * ratio) for v in WORD_STRIP) if what == "word" else (bgr.shape[1], int(SENTENCE_H * ratio))
            x0 = int(min(max(point[0] - sw / 2, 0), max(bgr.shape[1] - sw, 0)))
            y0 = int(min(max(point[1] - sh / 2, 0), max(bgr.shape[0] - sh, 0)))
            self._run(kind, bgr[y0:y0 + sh, x0:x0 + sw].copy(), (point[0] - x0, point[1] - y0), part=what)
            return
        self._run(kind, bgr, point)

    def _picked(self, kind, bgr, rect):
        self.picker = None
        if rect is None:
            return
        x, y = max(rect.x(), 0), max(rect.y(), 0)
        self._run(kind, bgr[y:y + rect.height(), x:x + rect.width()].copy(), None, block=True)

    def _run(self, kind, bgr, point, block=False, part=""):
        """OCR in a thread (about 0.2 s for a part, 1 s for a whole screen); point: only the paragraph there (part:
        only the "word" or "sentence" there)."""
        self.busy = True
        self.busy_changed.emit(True)

        engine = self.engine()

        def work():
            from .. import ocr
            try:
                words = ocr.recognise(bgr, block=block, engine=engine)
                if part:
                    text = (ocr.word_at if part == "word" else ocr.sentence_at)(words, *point)
                else:
                    text = ocr.paragraph_at(words, *point) if point is not None else ocr.text_of(words)
                print("unhindered: text from the screen: %d words" % len(text.split()), flush=True)
                self._done(kind, text, None)
            except RuntimeError as e:
                self._done(kind, "", str(e))
        threading.Thread(target=work, daemon=True).start()

    def _done(self, kind, text, error):
        self.busy = False
        self.busy_changed.emit(False)           # (signals cross to the window's thread by themselves)
        if error:
            self.failed.emit(tr("Could not read the screen: %s") % error)
        else:
            self.result.emit(kind, text)

    def restore_window(self):
        w = self.window
        if w is not None and w.isMinimized():
            w.showNormal()
