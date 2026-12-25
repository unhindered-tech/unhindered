"""The open pad on screen (pads.py): the grid, the cell your head picks, the option a gesture is doing and how
long until it becomes the capital. Always on top and never takes the keyboard (the letters must go to the window
you type in); an option can also be clicked with a mouse. Cells whose options have names (the screen reader pads)
list them one per line ("1 Say all"), the number being the gesture shown at the top. It shows at the bottom or the
top of the screen, or where it was dragged by its top line (app keys pad_place, pad_pos)."""
from PySide6.QtCore import QPoint, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import QWidget

from ..bindings import describe
from . import theme
from .pictures import card, is_picture, picture
from ..i18n import tr

CELL_W, CELL_H, TOP = 200, 96, 34
LINE_H = 21                     # a named option's line (cells with names are as tall as their longest list)
PICTURE_H = 176                 # a cell with a picture (talk pads): the symbol, the words under it
WORDS_H = 46                    # (the words' strip at the bottom of such a cell)
MOVE_SAID = {"row_next": "next row", "row_prev": "previous row", "col_next": "next column",
             "col_prev": "previous column"}
SHORT = {"Wink_Left": "L wink", "Brows_Up": "brows", "Wink_Right": "R wink", "Kiss": "kiss"}


class PadOverlay(QWidget):
    clicked = Signal(int, int)          # (cell, option) clicked with a mouse
    moved = Signal(int, int)            # dragged: the middle of its bottom edge is here now

    def __init__(self):
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint
                         | Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setMouseTracking(True)             # (the hand cursor over the line it is dragged by)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.view = None
        self.k, self.cell_w, self.cell_h = 1.0, CELL_W, CELL_H     # (the pad's size: set per view)
        self.place_, self.mine = "bottom", None     # where it shows; "mine": the middle of its bottom edge
        self._drag = None
        self.setWindowTitle(tr("unhindered pad"))

    def setup(self, place="bottom", pos=""):
        """Where pads show: "bottom", "top" or "mine" (pos "x,y": the middle of the bottom edge, so pads of every size
        stand on the same spot)."""
        try:
            x, y = (int(float(v)) for v in str(pos or "").split(","))
            mine = QPoint(x, y)
        except ValueError:
            mine = None
        if (place, mine) != (self.place_, self.mine):
            self.place_, self.mine = place, mine
            if self.view is not None and self._drag is None:
                self._put()

    def _put(self):
        """Moves to its place, always whole on the screen."""
        from PySide6.QtGui import QGuiApplication
        mine = self.mine if self.place_ == "mine" else None
        scr = (QGuiApplication.screenAt(mine) if mine is not None else None) or self.screen()
        if scr is None:
            return
        g, w, h = scr.availableGeometry(), self.width(), self.height()
        if mine is not None and QGuiApplication.screenAt(mine) is not None:
            x, y = mine.x() - w // 2, mine.y() - h
        else:                                   # bottom middle: the text you type is usually higher up
            x, y = g.x() + (g.width() - w) // 2, g.y() + 20 if self.place_ == "top" else g.y() + g.height() - h - 20
        self.move(max(g.x(), min(x, g.x() + g.width() - w)), max(g.y(), min(y, g.y() + g.height() - h)))

    def _screen_box(self):
        """The whole screen the pad is on (a full-screen pad)."""
        from PySide6.QtGui import QGuiApplication
        scr = (QGuiApplication.screenAt(self.mine) if self.mine is not None else None) or self.screen() \
            or QGuiApplication.primaryScreen()
        return scr.geometry() if scr is not None else None

    def words_h(self):
        """The strip under a picture for its words (two lines fit at any size)."""
        return max(WORDS_H * self.k, 42)

    def pt(self, size):
        """A letter size, grown with the pad."""
        return max(6, round(size * self.k))

    def show_view(self, view):
        """view: PadState.view() (None: hide)."""
        if view is None:
            if self.isVisible():
                self.hide()
            self.view = None
            return
        k = float(view.get("scale", 1.0) or 1.0)
        full = self._screen_box() if view.get("full") else None
        if full is not None:                    # the whole screen: cells as big as fit, letters grow with them
            self.cell_w = (full.width() - 20) / view["cols"]
            self.cell_h = (full.height() - TOP - 34) / view["rows"]
            k = max(0.6, min(self.cell_w / CELL_W, self.cell_h / cell_h(view), 3.0))
        else:
            self.cell_w, self.cell_h = CELL_W * k, cell_h(view) * k
        self.k = k
        shape = (view["cols"], view["rows"], round(self.cell_w), round(self.cell_h), bool(full))
        if self.view is None or self.view.get("shape") != shape:
            if full is not None:
                self.setGeometry(full)
            else:
                self.resize(round(view["cols"] * self.cell_w + 20), round(view["rows"] * self.cell_h + TOP + 34))
                self._put()
        self.setWindowOpacity(float(view.get("opacity", 1.0) or 1.0))
        self.view = dict(view, cell_h=self.cell_h, shape=shape)
        if not self.isVisible():
            self.show()
        self.update()

    def paintEvent(self, e):
        v = self.view
        if v is None:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        bg = QColor(theme.BG)
        bg.setAlpha(255)                        # (solid: the pad's opacity setting alone lets things show through)
        p.setBrush(bg)
        p.drawRoundedRect(QRectF(self.rect()), 12, 12)
        f = QFont()
        f.setPointSize(self.pt(11))
        f.setBold(True)
        p.setFont(f)
        p.setPen(QColor(theme.TEXT))
        p.drawText(QRectF(14, 6, self.width() - 28, TOP - 8), Qt.AlignLeft | Qt.AlignVCenter, "⠿  " + v["name"])
        f.setBold(False)
        f.setPointSize(self.pt(9))
        p.setFont(f)
        p.setPen(QColor(theme.DIM))
        sel = "   ".join("%d %s" % (k + 1, tr(SHORT[g]) if g in SHORT else describe(g)) for k, g in enumerate(v["select"]))
        holds = v.get("holds") or [0.8]
        p.drawText(QRectF(14, 6, self.width() - 28, TOP - 8), Qt.AlignRight | Qt.AlignVCenter,
                   sel + ((tr("   (hold = capital)")) if len(holds) == 1 else
                          tr("   (hold %s s)") % " / ".join("%g" % h for h in holds)))
        press, flash = v.get("press"), v.get("flash")
        for i, cell_v in enumerate(v["cells"]):
            label, options = cell_v[0], cell_v[1]
            icon = cell_v[2] if len(cell_v) > 2 else ""
            where = self.where(i)
            if where is None:                   # (does not fit the grid)
                continue
            r, rs = where[0], where[2]
            names = cell_v[3] if len(cell_v) > 3 else []
            box = self.cell_box(i)
            scan = v.get("scan")
            here = i == v.get("cell") or (scan is not None and scan[0] == "rows" and r <= scan[1] < r + rs)
            if (v.get("kinds") or [""] * len(v["cells"]))[i] == "typed":    # the text typed so far
                p.setPen(QColor(theme.LINE))
                p.setBrush(QColor(theme.BG))
                p.drawRoundedRect(box, 8, 8)
                f.setPointSize(self.pt(16))
                f.setBold(False)
                p.setFont(f)
                p.setPen(QColor(theme.TEXT))
                text = (v.get("typed") or "") + "▏"
                inner = box.adjusted(12, 4, -12, -4)
                shown = p.fontMetrics().elidedText(text, Qt.ElideLeft, int(inner.width()))   # (the end stays seen)
                p.drawText(inner, Qt.AlignLeft | Qt.AlignVCenter, shown)
                continue
            p.setPen(QColor(theme.ACCENT if here else theme.LINE))
            p.setBrush(QColor(theme.CARD if here else theme.PANEL))
            p.drawRoundedRect(box, 8, 8)
            p.setPen(QColor(theme.FAINT))
            f.setPointSize(self.pt(8))
            f.setBold(False)
            p.setFont(f)
            pic = picture(icon) if icon else None
            if pic is not None:                 # a picture (talk pads, own pictures): above the words, as big as fits
                card(p, box.adjusted(10, 8, -10, -self.words_h()), pic)
                icon = ""                       # (no small icon beside the label)
            if icon:                            # a program's icon (a start-menu pad)
                from .padspage import _icon
                side = round(22 * self.k)
                pm = _icon(icon).pixmap(side, side)
                if not pm.isNull():
                    p.drawPixmap(int(box.x() + 6), int(box.y() + 4), pm)
            p.drawText(box.adjusted(round(34 * self.k) if icon else 8, 4, -8, 0), Qt.AlignLeft | Qt.AlignTop, tr(label))
            if names:                           # one per line: the gesture's number, then what it does
                f.setPointSize(self.pt(10))
                for k, name in enumerate(names):
                    ob = self.option_box(i, k)
                    active = press is not None and press[0] == i and press[1] == k
                    done = flash is not None and flash[0] == i and flash[1] == k
                    if active or done:
                        p.setPen(Qt.NoPen)
                        p.setBrush(QColor(theme.OK if done else theme.ACCENT))
                        p.drawRoundedRect(ob, 5, 5)
                    f.setBold(here)
                    p.setFont(f)
                    p.setPen(QColor(theme.ON_ACCENT if active or done else (theme.TEXT if here else theme.DIM)))
                    p.drawText(ob.adjusted(6, 0, -4, 0), Qt.AlignLeft | Qt.AlignVCenter, "%d  %s" % (k + 1, tr(name)))
                continue
            # the options, 1..4 left to right
            room = self.cell_box(i).width() / max(len(options), 1)     # (a wide cell: room for bigger words)
            own = (v.get("sizes") or [0] * len(v["cells"]))[i]         # (a word cell's own text size)
            f.setPointSize(self.pt(own or (15 if max((len(o) for o in options), default=1) <= 2 else
                                           13 if room >= 120 * self.k else 10)))
            sub = v.get("sub")
            for k, o in enumerate(options):
                ob = self.option_box(i, k)
                active = press is not None and press[0] == i and press[1] == k
                done = flash is not None and flash[0] == i and flash[1] == k
                if sub is not None and sub == [i, k] and not (active or done):     # the word the head points at
                    p.setPen(QPen(QColor(theme.ACCENT), 2))
                    p.setBrush(Qt.NoBrush)
                    p.drawRoundedRect(ob, 6, 6)
                if active or done:
                    p.setPen(Qt.NoPen)
                    p.setBrush(QColor(theme.OK if done else theme.ACCENT))
                    p.drawRoundedRect(ob, 6, 6)
                    if active and press[2] < 1:     # how long until the capital
                        p.setBrush(QColor(theme.WARN))
                        p.drawRect(QRectF(ob.x(), ob.bottom() - 4, ob.width() * press[2], 4))
                f.setBold(here)
                p.setFont(f)
                p.setPen(QColor(theme.ON_ACCENT if active or done else (theme.TEXT if here else theme.DIM)))
                shown = press[3] if active and len(press) > 3 and press[3] else o     # what letting go would do now
                p.drawText(ob, Qt.AlignCenter | Qt.TextWordWrap, shown)   # (a phrase: on two lines)
        p.setPen(QColor(theme.FAINT))
        f.setPointSize(self.pt(8))
        f.setBold(False)
        p.setFont(f)
        p.drawText(QRectF(14, self.height() - 26, self.width() - 28, 20), Qt.AlignLeft | Qt.AlignVCenter,
                   (tr("scanning: your gesture picks the lit row, then the lit cell, then the lit option") if v.get("scan") else
                    tr("move: %s; then the gesture of the option") % self._moves(v["moves"]) if v.get("moves") else
                    tr("point your head at a cell, then the gesture of the option (or click the option)"))
                   + (tr("   … waiting: twice?") if v.get("pending") else ""))

    @staticmethod
    def _moves(moves):
        """The moves as "Kiss next row, Smile next column, Key F2 row 2"."""
        names = MOVE_SAID
        out = []
        for key, trig in moves.items():
            what = (tr(names[key]) if key in names else
                    tr("row %d") % int(key[4:]) if key.startswith("row_") else tr("column %s") % chr(64 + int(key[4:])))
            out.append("%s %s" % (describe(trig), what))
        return ", ".join(out)

    def where(self, i):
        """[row, col, rows, cols] of cell i (from the view; a view without places: one place per cell)."""
        v = self.view
        got = v.get("where")
        if got is not None:
            return got[i] if i < len(got) else None
        r, c = divmod(i, v["cols"])
        return [r, c, 1, 1]

    def cell_box(self, i):
        r, c, rs, cs = self.where(i) or [0, 0, 1, 1]
        return QRectF(10 + c * self.cell_w + 3, TOP + r * self.cell_h + 3, cs * self.cell_w - 6, rs * self.cell_h - 6)

    def option_box(self, i, k):
        """Where option k of cell i is drawn (and can be clicked)."""
        cell_v = self.view["cells"][i]
        box = self.cell_box(i)
        if len(cell_v) > 3 and cell_v[3]:
            line = LINE_H * self.k
            return QRectF(box.x() + 4, box.y() + 24 * self.k + k * line, box.width() - 8, line - 2)
        n = max(len(cell_v[1]), 1)
        w = (box.width() - 12) / n
        if len(cell_v) > 2 and is_picture(cell_v[2]):     # (under the picture)
            return QRectF(box.x() + 6 + k * w, box.bottom() - self.words_h(), w - 4, self.words_h() - 4)
        return QRectF(box.x() + 6 + k * w, box.y() + 26 * self.k, w - 4, box.height() - 34 * self.k)

    def option_at(self, x, y):
        """(cell, option) under a point of this window, or None."""
        v = self.view
        if v is None:
            return None
        for i, cell_v in enumerate(v["cells"]):
            if self.where(i) is None or not self.cell_box(i).contains(x, y):
                continue
            n = len(cell_v[3]) if len(cell_v) > 3 and cell_v[3] else len(cell_v[1])
            for k in range(n):
                if self.option_box(i, k).contains(x, y):
                    return i, k
        return None

    def mousePressEvent(self, e):
        """An option is clicked; the top line (and any place between the cells) drags the pad."""
        hit = self.option_at(e.position().x(), e.position().y())
        if hit is not None:
            self.clicked.emit(*hit)
        elif e.button() == Qt.LeftButton and not (self.view or {}).get("full"):   # (full screen: stays put)
            self._drag = e.globalPosition().toPoint() - self.pos()

    def mouseMoveEvent(self, e):
        if self._drag is not None:
            self.setCursor(Qt.ClosedHandCursor)
            self.move(e.globalPosition().toPoint() - self._drag)
        else:
            self.setCursor(Qt.OpenHandCursor if e.position().y() < TOP else Qt.ArrowCursor)

    def mouseReleaseEvent(self, e):
        if self._drag is None:
            return
        at, self._drag = e.globalPosition().toPoint() - self._drag, None
        self.setCursor(Qt.OpenHandCursor)
        self.moved.emit(at.x() + self.width() // 2, at.y() + self.height())


def cell_h(view):
    """A cell's height: room for a list of named options when the pad has them."""
    most = max((len(c[3]) for c in view["cells"] if len(c) > 3 and c[3]), default=0)
    pictures = any(len(c) > 2 and is_picture(c[2]) for c in view["cells"])
    return max(CELL_H, 30 + most * LINE_H if most else 0, PICTURE_H if pictures else 0)
