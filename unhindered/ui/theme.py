"""Colours and the style sheet (Fusion style): dark, light and high contrast looks, one accent colour; text size and
spacing settings."""
import re

from PySide6.QtCore import QCoreApplication, QEvent, QObject, Qt
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QAbstractScrollArea, QAbstractSlider, QAbstractSpinBox, QComboBox, QScrollBar

# contrast (WCAG 2.2) in every look, checked by tests.run_all check_theme_contrast: text (faint and status colours
# too) >= 4.5 on BG, PANEL and CARD; EDGE, the border of controls, >= 3; ON_ACCENT = text on the accent colour,
# ON_STATUS = on a status colour. LINE is decoration only (card edges, dividers), KNOB a switch's knob.
# Within a look no two names share a value (FFFFFF / FFFFFE): relook() finds the colours in use by their value.
LOOKS = {   # the app's look (app key "look"). FOCUS: the outline of the control with the keyboard focus
    "dark": dict(BG="#16191d", PANEL="#1d2126", CARD="#23282e", LINE="#323840", EDGE="#6b7580", TEXT="#e6e8eb",
                 DIM="#9aa3ad", FAINT="#8a929b", ACCENT="#4c9aff", ON_ACCENT="#0d1117", FOCUS="#e6e8ec",
                 KNOB="#e6e8ed", ON_STATUS="#111111"),
    "light": dict(BG="#eef1f4", PANEL="#ffffff", CARD="#f7f9fb", LINE="#cdd4db", EDGE="#747e88", TEXT="#1a1f24",
                  DIM="#48525c", FAINT="#58636e", ACCENT="#0b5cc4", ON_ACCENT="#fffffe", FOCUS="#1a1f25",
                  KNOB="#fffffd", ON_STATUS="#fffffc"),
    # black, white text and edges, a yellow accent: for low vision (text 21:1, the accent 15:1)
    "high contrast": dict(BG="#000000", PANEL="#000001", CARD="#0b0b0b", LINE="#9a9a9a", EDGE="#fffffe",
                          TEXT="#ffffff", DIM="#f2f2f2", FAINT="#dcdcdc", ACCENT="#ffd400", ON_ACCENT="#000002",
                          FOCUS="#ffd401", KNOB="#fffffd", ON_STATUS="#111111"),
}
BG = PANEL = CARD = LINE = EDGE = TEXT = DIM = FAINT = ACCENT = ON_ACCENT = FOCUS = KNOB = ON_STATUS = ""    # set_look()
LOOK = "dark"
SCALE = 1.0                     # the text size in use (text_settings)

# status colours (good / warning / bad; also the safe-zone maps). "colour-blind": blue / yellow / a soft red, which
# stay apart (CIE76 delta E >= 30) under simulated protan / deutan / tritan colour blindness (Machado et al. 2009);
# the standard green / orange / red falls to 15 between good and bad (deutan). On light backgrounds: darker ones.
PALETTES = {"standard": ("#3fc27a", "#f0a030", "#f06a6a"), "colour-blind": ("#56b4e9", "#f0e442", "#e06c65")}
LIGHT_PALETTES = {"standard": ("#17753f", "#955a00", "#c02f2f"), "colour-blind": ("#006a9f", "#836900", "#a64253")}
OK, WARN, BAD = PALETTES["standard"]
PALETTE = "standard"


def palettes(look):
    return LIGHT_PALETTES if look == "light" else PALETTES


def set_look(name):
    """Use a look for what is drawn or made from now on (relook() changes a window that is already there)."""
    global LOOK
    LOOK = name if name in LOOKS else "dark"
    globals().update(LOOKS[LOOK])
    set_palette(PALETTE)


def set_palette(name):
    """Use a status palette, in the shades of the look in use."""
    global OK, WARN, BAD, PALETTE
    PALETTE = name if name in PALETTES else "standard"
    OK, WARN, BAD = palettes(LOOK)[PALETTE]


set_look("dark")


class _Night:
    """The colours for what is always dark, also in the light look: camera pictures and the full-screen windows with a
    dot to look at (a white screen would dazzle, and light the face differently)."""

    def __getattr__(self, name):
        if name in ("OK", "WARN", "BAD"):
            return PALETTES[PALETTE][("OK", "WARN", "BAD").index(name)]
        look = LOOKS["high contrast" if LOOK == "high contrast" else "dark"]
        return look[name] if name in look else globals()[name]


NIGHT = _Night()
CYAN = "#40d0d0"

STYLE = """
QWidget { color: %(TEXT)s; font-size: 10pt; }
QMainWindow, QWidget#root { background: %(BG)s; }
QWidget#side { background: %(PANEL)s; }
QListWidget#nav { background: %(PANEL)s; border: none; padding: 8px 0; outline: none; font-size: 10.5pt; }
QListWidget#nav::item { padding: 9px 18px; border-left: 3px solid transparent; color: %(DIM)s; }
QListWidget#nav::item:selected { background: %(CARD)s; color: %(TEXT)s; border-left: 6px solid %(ACCENT)s;
    padding-left: 15px; }
QListWidget#nav::item:selected:focus { border: 2px solid %(FOCUS)s; border-left: 6px solid %(ACCENT)s;
    padding: 7px 16px 7px 15px; }
QListWidget#nav::item:hover:!selected { color: %(TEXT)s; }
QFrame#header { background: %(PANEL)s; border-bottom: 1px solid %(LINE)s; }
QFrame#card { background: %(CARD)s; border: 1px solid %(LINE)s; border-radius: 10px; }
QLabel#title { font-size: 15pt; font-weight: 600; }
QLabel#cardtitle { font-size: 11pt; font-weight: 600; }
QLabel#help { color: %(DIM)s; }
QLabel#faint { color: %(FAINT)s; font-size: 9pt; }
QLabel#pill { border-radius: 10px; padding: 3px 10px; font-weight: 600; }
QLabel#lab { color: %(WARN)s; border: 1px solid %(WARN)s; border-radius: 6px; padding: 1px 6px; font-size: 9pt; font-weight: 600; }
QScrollArea { border: none; background: transparent; }
QScrollArea > QWidget > QWidget { background: transparent; }
QPushButton, QToolButton { background: %(CARD)s; border: 1px solid %(EDGE)s; border-radius: 6px; padding: 5px 12px; }
QPushButton:hover, QToolButton:hover { border-color: %(ACCENT)s; }
QPushButton:pressed { background: %(LINE)s; }
QPushButton#primary { background: %(ACCENT)s; border-color: %(ACCENT)s; color: %(ON_ACCENT)s; font-weight: 600; }
QPushButton#helpicon { background: transparent; color: %(DIM)s; border: 1px solid %(EDGE)s; border-radius: 12px;
                       min-width: 22px; min-height: 22px; padding: 0px; font-weight: 600; }
QPushButton#helpicon:hover { color: %(TEXT)s; border-color: %(ACCENT)s; }
QPushButton#danger:hover { border-color: %(BAD)s; color: %(BAD)s; }
QPushButton:checked { background: %(ACCENT)s; border-color: %(ACCENT)s; color: %(ON_ACCENT)s; }
QPushButton:disabled { color: %(FAINT)s; border-color: %(LINE)s; }
QPushButton#primary:disabled { background: %(CARD)s; border-color: %(LINE)s; color: %(FAINT)s; font-weight: 400; }
QPushButton:focus, QToolButton:focus { border: 2px solid %(FOCUS)s; padding: 4px 11px; }
QPushButton#primary:focus, QPushButton:checked:focus { border: 2px solid %(TEXT)s; }
QComboBox, QLineEdit, QSpinBox, QDoubleSpinBox, QPlainTextEdit {
    background: %(PANEL)s; border: 1px solid %(EDGE)s; border-radius: 6px; padding: 4px 8px; }
QComboBox:focus, QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QPlainTextEdit:focus {
    border: 2px solid %(FOCUS)s; padding: 3px 7px; }
QComboBox { combobox-popup: 0; padding-right: 26px; }
QComboBox::drop-down { subcontrol-origin: border; subcontrol-position: top right; width: 22px; border: none; }
QSpinBox, QDoubleSpinBox { padding-right: 24px; }
QSpinBox::up-button, QDoubleSpinBox::up-button { subcontrol-origin: border; subcontrol-position: top right; width: 20px;
    border-left: 1px solid %(LINE)s; border-bottom: 1px solid %(LINE)s; border-top-right-radius: 6px; }
QSpinBox::down-button, QDoubleSpinBox::down-button { subcontrol-origin: border; subcontrol-position: bottom right;
    width: 20px; border-left: 1px solid %(LINE)s; border-bottom-right-radius: 6px; }
QSpinBox::up-button:hover, QDoubleSpinBox::up-button:hover, QSpinBox::down-button:hover,
QDoubleSpinBox::down-button:hover { background: %(LINE)s; }
QSpinBox::up-arrow, QDoubleSpinBox::up-arrow { image: url(%(UP)s); width: 10px; height: 10px; }
QSpinBox::down-arrow, QDoubleSpinBox::down-arrow, QComboBox::down-arrow { image: url(%(DOWN)s); width: 10px;
    height: 10px; }
QSpinBox::up-arrow:disabled, QDoubleSpinBox::up-arrow:disabled { image: url(%(UP_OFF)s); }
QSpinBox::down-arrow:disabled, QDoubleSpinBox::down-arrow:disabled, QComboBox::down-arrow:disabled {
    image: url(%(DOWN_OFF)s); }
QListView { background: %(PANEL)s; border: 1px solid %(EDGE)s; border-radius: 6px; }
QGroupBox { border: 1px solid %(LINE)s; border-radius: 8px; margin-top: 1.2em; padding-top: 6px; }
QGroupBox::title { subcontrol-origin: margin; left: 10px; padding: 0 4px; color: %(DIM)s; }
QComboBox QAbstractItemView { background: %(PANEL)s; selection-background-color: %(ACCENT)s;
    selection-color: %(ON_ACCENT)s; }
QSlider { padding: 3px 0; min-height: 26px; }
QSlider::groove:horizontal { height: 4px; background: %(EDGE)s; border-radius: 2px; }
QSlider::sub-page:horizontal { background: %(ACCENT)s; border-radius: 2px; }
QSlider::handle:horizontal { background: %(TEXT)s; width: 18px; margin: -7px 0; border-radius: 9px; }
QSlider::handle:horizontal:focus { background: %(ACCENT)s; border: 2px solid %(FOCUS)s; width: 14px; }
QCheckBox, QRadioButton { border: 2px solid transparent; border-radius: 5px; padding: 1px 3px; min-height: 24px; }
QCheckBox:focus, QRadioButton:focus { border-color: %(FOCUS)s; }
QCheckBox::indicator { width: 16px; height: 16px; }
QTableWidget { background: %(PANEL)s; border: 1px solid %(EDGE)s; border-radius: 6px; gridline-color: %(LINE)s; }
QHeaderView::section { background: %(CARD)s; color: %(DIM)s; border: none; padding: 6px; }
QScrollBar:vertical { background: %(PANEL)s; width: 16px; margin: 0; }
QScrollBar:horizontal { background: %(PANEL)s; height: 16px; margin: 0; }
QScrollBar::handle:vertical { background: %(EDGE)s; min-height: 40px; border-radius: 6px; margin: 2px; }
QScrollBar::handle:horizontal { background: %(EDGE)s; min-width: 40px; border-radius: 6px; margin: 2px; }
QScrollBar::handle:hover { background: %(DIM)s; }
QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: none; }
QToolTip { background: %(CARD)s; color: %(TEXT)s; border: 1px solid %(LINE)s; }
"""


class _NoWheelChange(QObject):
    """Scrolling over a dropdown, slider or number field scrolls the page instead of changing the value,
    unless the control was clicked first (otherwise scrolling the page changes values by accident)."""

    def eventFilter(self, obj, ev):
        # (every event of the whole app passes here: the type is read once, other events leave at once)
        t = ev.type()
        if t == _WHEEL:
            if isinstance(obj, (QComboBox, QAbstractSlider, QAbstractSpinBox)) and not isinstance(obj, QScrollBar) \
                    and not obj.hasFocus():
                # (a scroll bar is a slider too: catching it sent the wheel to itself forever: the app hung)
                w = obj.parentWidget()
                while w is not None and not isinstance(w, QAbstractScrollArea):
                    w = w.parentWidget()
                if w is not None:
                    QCoreApplication.sendEvent(w.verticalScrollBar(), ev)
                return True
            return False
        if t != _POLISH or not isinstance(obj, (QComboBox, QAbstractSlider, QAbstractSpinBox)):
            return False
        if isinstance(obj, QComboBox):
            if obj.sizeAdjustPolicy() == QComboBox.AdjustToContentsOnFirstShow or obj.property("fitted"):
                # a dropdown may be narrower than its longest choice (shortened; the list shows it all): with big text,
                # long choices made whole pages scroll sideways. At the normal size room for most choices whole
                obj.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
                obj.setMinimumContentsLength(_letters(SCALE))
                obj.setProperty("fitted", True)
            # the list drops down under the box with a scroll bar (combobox-popup: 0 in the style sheet), not the
            # menu-like popup whose scroll arrows scroll as soon as the pointer rests on them (a head pointer
            # rests a lot): up to 20 choices without scrolling
            obj.setMaxVisibleItems(20)
        if not isinstance(obj, QScrollBar) and obj.focusPolicy() not in (Qt.ClickFocus, Qt.NoFocus):
            obj.setFocusPolicy(Qt.StrongFocus)  # the wheel alone does not give them focus (a control made
                                                # click-only stays so)
        return False


_WHEEL, _POLISH = QEvent.Wheel, QEvent.Polish


def _scaled(style, scale):
    """The style sheet with every font size times scale, and the tick boxes' size too (16 px boxes stayed tiny beside
    text twice the size: hard to see and to point at)."""
    style = re.sub(r"font-size: ([0-9.]+)pt", lambda m: "font-size: %.1fpt" % (float(m.group(1)) * scale), style)
    return re.sub(r"(::indicator \{ width: )(\d+)px; height: (\d+)px",
                  lambda m: "%s%dpx; height: %dpx" % (m.group(1), round(int(m.group(2)) * scale),
                                                      round(int(m.group(3)) * scale)), style)


TYPEFACES = ("system", "atkinson")
_SYSTEM_FAMILY = []         # the system's own font family, before a typeface was chosen


def typeface_family(name):
    """The font family for a typeface setting: "atkinson" = Atkinson Hyperlegible (bundled; made by the Braille
    Institute for low vision: letters that are hard to mix up, such as I l 1 and O 0), "system" = the system's."""
    if name == "atkinson":
        from pathlib import Path
        from PySide6.QtGui import QFontDatabase
        families = []
        for f in sorted((Path(__file__).resolve().parent.parent / "fonts").glob("AtkinsonHyperlegible-*.ttf")):
            i = QFontDatabase.addApplicationFont(str(f))
            families += QFontDatabase.applicationFontFamilies(i) if i >= 0 else []
        if families:
            return families[0]
    return _SYSTEM_FAMILY[0] if _SYSTEM_FAMILY else None


def text_settings(app, scale=1.0, spacing=0, typeface="system"):
    """Text for reading comfort (options; bigger text and more spacing help some readers with dyslexia):
    font sizes times scale, letter spacing +spacing %, word spacing along with it; the
    typeface (TYPEFACES)."""
    from PySide6.QtGui import QFont
    font = app.font()
    if not _SYSTEM_FAMILY:
        _SYSTEM_FAMILY.append(font.family())
    family = typeface_family(typeface)
    if family:
        font.setFamily(family)
    font.setLetterSpacing(QFont.PercentageSpacing, 100.0 + spacing)
    font.setWordSpacing(spacing * 0.3)
    app.setFont(font)
    global SCALE
    if scale != SCALE:                          # dropdowns made already: their room for letters follows the size
        for w in app.allWidgets():
            if isinstance(w, QComboBox) and w.property("fitted"):
                w.setMinimumContentsLength(_letters(scale))
    SCALE = scale
    sheet = _sheet(scale)
    if app.styleSheet() != sheet:               # (a style sheet restyles every widget, even when it is the same)
        app.setStyleSheet(sheet)


def _letters(scale):
    """How many letters a dropdown has room for: most choices whole at the normal size; with big text fewer (long
    choices made whole pages scroll sideways; the list still shows them whole)."""
    return 14 if scale > 1.15 else 30


def _arrow(colour, up):
    """A small arrow picture (number boxes, dropdowns) in a colour, made once and kept in the cache folder: a style
    sheet that styles those boxes' parts draws no arrow of its own, and takes a picture only from a file."""
    from PySide6.QtCore import QPointF
    from PySide6.QtGui import QImage, QPainter, QPainterPath
    from .. import system
    folder = system.cache_dir() / "unhindered-arrows"
    path = folder / ("%s-%s.png" % (colour.lstrip("#"), "up" if up else "down"))
    if not path.exists():
        try:
            folder.mkdir(parents=True, exist_ok=True)
            size = 20                                   # (drawn at twice the shown size: sharp on scaled screens)
            img = QImage(size, size, QImage.Format_ARGB32)
            img.fill(Qt.transparent)
            p = QPainter(img)
            p.setRenderHint(QPainter.Antialiasing)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(colour))
            top, bottom = (6.0, 14.0) if up else (14.0, 6.0)
            tri = QPainterPath(QPointF(3, bottom))
            tri.lineTo(QPointF(17, bottom))
            tri.lineTo(QPointF(10, top))
            tri.closeSubpath()
            p.drawPath(tri)
            p.end()
            img.save(str(path))
        except OSError:
            return ""
    return path.as_posix()


def _sheet(scale):
    arrows = dict(UP=_arrow(TEXT, True), DOWN=_arrow(TEXT, False), UP_OFF=_arrow(FAINT, True),
                  DOWN_OFF=_arrow(FAINT, False))
    return _scaled(STYLE % dict(BG=BG, PANEL=PANEL, CARD=CARD, LINE=LINE, TEXT=TEXT, DIM=DIM, FAINT=FAINT, ACCENT=ACCENT,
                                BAD=BAD, WARN=WARN, EDGE=EDGE, ON_ACCENT=ON_ACCENT, FOCUS=FOCUS, **arrows), scale)


def text_restyles(app, scale=1.0, spacing=0, typeface="system"):
    """Would text_settings() change the style sheet (slow: about a second with all the pages built)?"""
    return app.styleSheet() != _sheet(scale)


def _style():
    """Fusion, with tick boxes and radio buttons drawn plainly: a box with a clear edge (EDGE: Fusion's own edge was nearly invisible on
    the dark cards), filled with the accent and a tick when on; a click on a slider moves it there."""
    from PySide6.QtCore import QPointF, QRectF
    from PySide6.QtGui import QPainter, QPainterPath, QPen
    from PySide6.QtWidgets import QProxyStyle, QStyle

    ARROWS = (QStyle.PE_IndicatorSpinUp, QStyle.PE_IndicatorSpinDown, QStyle.PE_IndicatorArrowDown,
              QStyle.PE_IndicatorArrowUp)

    class Style(QProxyStyle):
        def styleHint(self, hint, option=None, widget=None, data=None):
            if hint == QStyle.SH_Slider_AbsoluteSetButtons:     # a click on a slider puts it there (a head pointer
                return int(Qt.LeftButton.value)                 # need not grab the small handle)
            return super().styleHint(hint, option, widget, data)

        def drawPrimitive(self, element, option, painter, widget=None):
            if element in ARROWS:                               # number box and dropdown arrows: a plain triangle in
                r = QRectF(option.rect)                         # the text colour (Fusion's followed no look)
                w = min(r.width(), r.height()) * 0.42
                c = r.center()
                up = element in (QStyle.PE_IndicatorSpinUp, QStyle.PE_IndicatorArrowUp)
                h = w * 0.55 * (-1 if up else 1)
                tri = QPainterPath(QPointF(c.x() - w / 2, c.y() - h / 2))
                tri.lineTo(QPointF(c.x() + w / 2, c.y() - h / 2))
                tri.lineTo(QPointF(c.x(), c.y() + h / 2))
                tri.closeSubpath()
                painter.save()
                painter.setRenderHint(QPainter.Antialiasing)
                painter.setPen(Qt.NoPen)
                painter.setBrush(QColor(TEXT if option.state & QStyle.State_Enabled else FAINT))
                painter.drawPath(tri)
                painter.restore()
                return None
            if element == QStyle.PE_IndicatorRadioButton:       # the same, round, with a dot when picked
                r = QRectF(option.rect).adjusted(1, 1, -1, -1)
                on = bool(option.state & QStyle.State_On)
                painter.save()
                painter.setRenderHint(QPainter.Antialiasing)
                painter.setPen(QPen(QColor(ACCENT if on else EDGE), 1.5))
                painter.setBrush(QColor(PANEL))
                painter.drawEllipse(r)
                if on:
                    painter.setPen(Qt.NoPen)
                    painter.setBrush(QColor(ACCENT))
                    painter.drawEllipse(r.center(), r.width() * 0.28, r.height() * 0.28)
                painter.restore()
                return None
            if element != QStyle.PE_IndicatorCheckBox:
                return super().drawPrimitive(element, option, painter, widget)
            r = QRectF(option.rect).adjusted(1, 1, -1, -1)
            on = bool(option.state & QStyle.State_On)
            enabled = bool(option.state & QStyle.State_Enabled)
            painter.save()
            painter.setRenderHint(QPainter.Antialiasing)
            painter.setPen(QPen(QColor(ACCENT if on else EDGE), 1.5))
            fill = QColor(ACCENT if on else PANEL)
            if not enabled:
                fill.setAlpha(110)
            painter.setBrush(fill)
            painter.drawRoundedRect(r, 3, 3)
            if on:
                tick = QPainterPath(QPointF(r.left() + r.width() * 0.22, r.top() + r.height() * 0.52))
                tick.lineTo(QPointF(r.left() + r.width() * 0.42, r.top() + r.height() * 0.72))
                tick.lineTo(QPointF(r.left() + r.width() * 0.78, r.top() + r.height() * 0.30))
                painter.setPen(QPen(QColor(ON_ACCENT), 2.0))
                painter.setBrush(Qt.NoBrush)
                painter.drawPath(tick)
            elif option.state & QStyle.State_NoChange:
                painter.fillRect(r.adjusted(3, r.height() / 2 - 1, -3, -r.height() / 2 + 1), QColor(TEXT))
            painter.restore()
    return Style("Fusion")


def _qt_palette(app):
    p = QPalette()
    for role, colour in ((QPalette.Window, BG), (QPalette.WindowText, TEXT), (QPalette.Base, PANEL),
                         (QPalette.AlternateBase, CARD), (QPalette.Text, TEXT), (QPalette.Button, CARD),
                         (QPalette.ButtonText, TEXT), (QPalette.Highlight, ACCENT),
                         (QPalette.HighlightedText, ON_ACCENT), (QPalette.ToolTipBase, CARD),
                         (QPalette.ToolTipText, TEXT), (QPalette.PlaceholderText, FAINT)):
        p.setColor(role, QColor(colour))
    app.setPalette(p)


def _in_use():
    return dict(LOOKS[LOOK], OK=OK, WARN=WARN, BAD=BAD)


def relook(app, look, palette, scale=1.0):
    """Another look or status palette while the windows are there. Colours that widgets were given when they were made
    (their own style sheets, coloured words in labels, list and table items, bars) are replaced by the new look's."""
    from PySide6.QtWidgets import QLabel, QListWidget, QPushButton, QTableWidget
    old = _in_use()
    set_look(look)
    set_palette(palette)
    new = _in_use()
    swap = {old[k]: new[k] for k in old if old[k] != new[k]}
    if not swap:
        return
    found = re.compile("|".join(swap))

    def fix(text):
        return found.sub(lambda m: swap[m.group(0)], text)

    def fix_item(it):
        if it is not None and it.foreground().style() != Qt.NoBrush:
            colour = it.foreground().color().name()
            if colour in swap:
                it.setForeground(QColor(swap[colour]))
    for w in app.allWidgets():
        sheet = w.styleSheet()
        if sheet and found.search(sheet):
            w.setStyleSheet(fix(sheet))
        if isinstance(w, QLabel) and found.search(w.text()):
            w.setText(fix(w.text()))
        elif isinstance(w, QPushButton) and w.property("records"):
            from .widgets import recording
            recording(w)
        elif isinstance(w, (QListWidget, QTableWidget)):
            was = w.blockSignals(True)          # (a colour is not a change of what the table says)
            if isinstance(w, QListWidget):
                for r in range(w.count()):
                    fix_item(w.item(r))
            else:
                for r in range(w.rowCount()):
                    for c in range(w.columnCount()):
                        fix_item(w.item(r, c))
            w.blockSignals(was)
        for name in ("colour", "edge"):         # (widgets that draw themselves with a colour they were given)
            value = vars(w).get(name) if hasattr(w, "__dict__") else None
            if isinstance(value, str) and value in swap:
                setattr(w, name, swap[value])
        if isinstance(getattr(w, "marks", None), list):
            w.marks = [(m[0], swap.get(m[1], m[1]), *m[2:]) if isinstance(m, tuple) and len(m) > 1
                       and isinstance(m[1], str) else m for m in w.marks]
    _qt_palette(app)
    app.setStyleSheet(_sheet(scale))


def apply(app, scale=1.0, spacing=0, palette="standard", look="dark", typeface="system"):
    set_look(look)
    set_palette(palette)
    app.setStyle(_style())
    _qt_palette(app)
    text_settings(app, scale, spacing, typeface)
    app._no_wheel = _NoWheelChange(app)
    from .widgets import install_headings
    install_headings()
    app.installEventFilter(app._no_wheel)
