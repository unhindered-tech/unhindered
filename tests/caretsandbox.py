"""Run inside xvfb-run + dbus-run-session (its own display and session bus, never the desktop session): a GTK text
field moves its own caret; caret.CaretWatcher must report each place, switch the accessibility interface on while it
follows and back off after. Prints CARET OK on success."""
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
GTK = """
import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk, GLib
w = Gtk.Window(); w.move(100, 100); e = Gtk.Entry(); e.set_text("hello world this is a test"); w.add(e); w.show_all()
e.grab_focus()
pos = [0]
def step():
    pos[0] = (pos[0] + 4) % 24; e.set_position(pos[0]); return True
GLib.timeout_add(250, step)
GLib.timeout_add(4000, Gtk.main_quit)
Gtk.main()
"""


TYPE = """
import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk, GLib
w = Gtk.Window(); e = Gtk.Entry(); w.add(e); w.show_all(); e.grab_focus()
typed = list("Hello wrld, ok then ") + ["pasted text that is long "]
def step():
    if not typed:
        Gtk.main_quit(); return False
    t = typed.pop(0)
    e.insert_text(t, e.get_position()); e.set_position(e.get_position() + len(t))
    return True
GLib.timeout_add(1500, lambda: GLib.timeout_add(120, step) and False)
Gtk.main()
"""


SECRET = """
import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk, GLib
w = Gtk.Window(); e = Gtk.Entry(); e.set_visibility(False); w.add(e); w.show_all(); e.grab_focus()
typed = list("secret word here ")
def step():
    if not typed:
        Gtk.main_quit(); return False
    t = typed.pop(0)
    e.insert_text(t, e.get_position()); e.set_position(e.get_position() + len(t))
    return True
GLib.timeout_add(1500, lambda: GLib.timeout_add(120, step) and False)
Gtk.main()
"""


def secret_check(app, QTimer):
    """A password field (GTK, text hidden): nothing typed in it is followed: no letters, words or word so far."""
    from unhindered.caret import TypingEcho
    e = TypingEcho()
    assert e.start(), e.error
    got = []
    e.word.connect(lambda w: got.append(("word", w)))
    e.letter.connect(lambda c: got.append(("letter", c)))
    e.typing.connect(lambda w, at: got.append(("typing", w)) if w else None)
    gtk = subprocess.Popen(["/usr/bin/python3", "-c", SECRET], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    QTimer.singleShot(5000, app.quit)
    app.exec()
    gtk.wait(5)
    roles = dict(getattr(e, "_roles", {}))
    e.stop()
    assert got == [], got
    return sorted({r for r, _ in roles.values()}, key=str)


FOCUS = """
import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk, GLib
w = Gtk.Window(); box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL); w.add(box)
views = []
for text in ("first field", "second field. Its cursor never moves."):
    v = Gtk.TextView(); v.get_buffer().set_text(text); box.add(v); views.append(v)
w.show_all(); views[0].grab_focus()
GLib.timeout_add(300, lambda: w.get_window().focus(0) and False)      # (no window manager: the window takes the focus)
GLib.timeout_add(1500, lambda: views[1].grab_focus() and False)
GLib.timeout_add(4000, Gtk.main_quit)
Gtk.main()
"""


FOCUSES = """
import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk, GLib
w = Gtk.Window(title="Form"); box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL); w.add(box)
save = Gtk.Button(label="Save"); bold = Gtk.CheckButton(label="Bold"); bold.set_active(True)
name = Gtk.Entry(); name.set_text("Anna"); name.get_accessible().set_name("Name")
pin = Gtk.Entry(); pin.set_visibility(False); pin.set_text("1234"); pin.get_accessible().set_name("PIN")
for x in (save, bold, name, pin):
    box.add(x)
w.show_all(); w.get_window().focus(0)
order = [bold, save, name, pin]           # (the first button has the focus from the start: no event of its own)
def step():
    if not order:
        Gtk.main_quit(); return False
    order.pop(0).grab_focus(); return True
GLib.timeout_add(1500, lambda: GLib.timeout_add(600, step) and False)
Gtk.main()
"""


def focus_reader_check(app, QTimer):
    """Saying what gets the focus in another program: a GTK form's button, check box, field and password field,
    each said once, the password's text never."""
    from unhindered.ui.focusreader import FocusReader
    r = FocusReader()
    said = []
    r.said.connect(said.append)
    assert r.start(), r.error
    gtk = subprocess.Popen(["/usr/bin/python3", "-c", FOCUSES], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    QTimer.singleShot(5500, app.quit)
    app.exec()
    gtk.wait(5)
    r.stop()
    joined = " | ".join(said)
    assert "Save, push button" in joined and "Bold, check box, checked" in joined, said
    assert "Name, text, Anna" in joined and "PIN" in joined and "1234" not in joined, said
    return said


EXPLORE_FORM = """
import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk, GLib
w = Gtk.Window(title="Form"); box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL); w.add(box)
save = Gtk.Button(label="Save"); bold = Gtk.CheckButton(label="Bold")
name = Gtk.Entry(); name.set_text("Anna"); name.get_accessible().set_name("Name")
for x in (save, bold, name):
    box.add(x)
w.show_all(); name.grab_focus()
GLib.timeout_add(300, lambda: w.get_window().focus(0) and False)      # (no window manager: the window takes the focus)
GLib.timeout_add(1500, lambda: save.grab_focus() and False)
GLib.timeout_add(6000, Gtk.main_quit)
Gtk.main()
"""


def explore_check(app, QTimer):
    """Exploring another program's window: from the focused button to the check box, ticked through the explorer,
    on to the field; the window's own edge."""
    from unhindered import explore
    from unhindered.caret import CaretWatcher
    from unhindered.focusread import describe
    w = CaretWatcher()
    assert w.start(), w.error
    gtk = subprocess.Popen(["/usr/bin/python3", "-c", EXPLORE_FORM], stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL)
    said = []

    def go():
        try:
            walks()
        except Exception as e:                  # (an exception in a Qt slot would be lost)
            said.append(("error", repr(e), None, None, None))

    def walks():
        walk = explore.Walk(explore.LinuxTree(w.address))
        for way in ("here", "next", "activate", "next", "next", "next"):
            out = explore.run(walk, way, w.focused)
            said.append((way, describe(out.get("info")), out.get("edge"), out.get("done"), out.get("rect")))
    QTimer.singleShot(3000, go)
    QTimer.singleShot(4500, app.quit)
    app.exec()
    gtk.kill()
    w.stop()
    got = [(x[0], x[1]) for x in said]
    assert got[:3] == [("here", "Save, push button"), ("next", "Bold, check box, not checked"),
                       ("activate", "Bold, check box, checked")], said
    assert said[3][1] == "Name, text, Anna" and said[5][2] == "next" and said[0][4] is not None, said
    return said


TABLE = r"""
import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk
w = Gtk.Window(title="Sheet")
store = Gtk.ListStore(str, str)
for r in (("Anna", "31"), ("Ben", "40")):
    store.append(r)
tv = Gtk.TreeView(model=store)
for i, h in enumerate(("Name", "Age")):
    tv.append_column(Gtk.TreeViewColumn(h, Gtk.CellRendererText(), text=i))
w.add(tv); w.show_all(); w.get_window().focus(0); tv.grab_focus()
Gtk.main()
"""


def table_check(app, QTimer):
    """A GTK list (its cells straight under the table): cell by cell through AT-SPI's Table interface, the column's
    header said when moving sideways, the table's edges."""
    from unhindered import explore
    from unhindered.caret import CaretWatcher
    w = CaretWatcher()
    assert w.start(), w.error
    gtk = subprocess.Popen(["/usr/bin/python3", "-c", TABLE], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    said = []

    def go():
        try:
            t = explore.LinuxTree(w.address)
            todo, table = t.children(("org.a11y.atspi.Registry", "/org/a11y/atspi/accessible/root")), None
            for _ in range(300):
                if not todo:
                    break
                e = todo.pop(0)
                if t.kind(e) == "table":
                    table = e
                    break
                todo += t.children(e)
            walk = explore.Walk(t)
            for way in ("cell below", "cell right", "cell below", "cell left", "cell above", "cell above", "cell right",
                        "cell right"):
                out = explore.run(walk, way, table)
                said.append(out.get("edge") or (out["info"]["name"], out["row"], out["column"], out.get("header")))
        except Exception as e:                  # (an exception in a Qt slot would be lost)
            said.append(("error", repr(e)))
    QTimer.singleShot(3000, go)
    QTimer.singleShot(4500, app.quit)
    app.exec()
    gtk.kill()
    w.stop()
    assert said == [("Anna", 1, 1, None), ("31", 1, 2, "Age"), ("40", 2, 2, None), ("Ben", 2, 1, "Name"),
                    ("Anna", 1, 1, None), "cell above", ("31", 1, 2, "Age"), "cell right"], said
    return said


def focus_check(app, QTimer):
    """A field that gets the keyboard focus without its cursor moving (switching back to a document) is the one to
    read from."""
    from unhindered.caret import CaretWatcher
    w = CaretWatcher()
    assert w.start(), w.error
    moves = []
    w.moved.connect(lambda *r: moves.append(r))
    gtk = subprocess.Popen(["/usr/bin/python3", "-c", FOCUS], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    got = []
    QTimer.singleShot(3000, lambda: got.append((w.text_at_caret(), len(moves))))
    QTimer.singleShot(3300, app.quit)
    app.exec()
    gtk.wait(5)
    w.stop()
    (text, n_moves), = got
    assert text is not None and text[0].startswith("second field"), (text, n_moves)
    return n_moves


def echo_check(app, QTimer):
    """Typing echo: a GTK field typed into letter by letter; the finished words come back, a paste does not."""
    from unhindered.caret import TypingEcho
    e = TypingEcho()
    assert e.start(), e.error
    words, letters, partial, befores = [], [], [], []
    e.word.connect(words.append)
    e.word.connect(lambda w: befores.append(e.word_before))
    e.letter.connect(letters.append)
    e.typing.connect(lambda w, at: partial.append(w))
    gtk = subprocess.Popen(["/usr/bin/python3", "-c", TYPE], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    QTimer.singleShot(6500, app.quit)
    app.exec()
    gtk.wait(5)
    e.stop()
    assert words == ["Hello", "wrld", "ok", "then"], words
    assert befores == ["", "Hello ", "Hello wrld, ", "Hello wrld, ok "], befores     # (the sentence before each)
    assert "".join(letters) == "Hellowrldokthen", letters
    assert partial[:5] == ["H", "He", "Hel", "Hell", "Hello"] and partial[5] == "", partial     # (word prediction)


PROGRESS = """
import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk, GLib
w = Gtk.Window(); box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL); w.add(box)
p = Gtk.ProgressBar(); s = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 100, 1)
box.add(p); box.add(s); w.show_all()
def step():
    p.set_fraction(min(1, p.get_fraction() + 0.07)); s.set_value(s.get_value() + 7); return p.get_fraction() < 1
GLib.timeout_add(1500, lambda: GLib.timeout_add(200, step) and False)
GLib.timeout_add(5500, Gtk.main_quit)
Gtk.main()
"""


def progress_check(app, QTimer):
    """A GTK progress bar filling up is said at its steps, in order, ending at 100; the slider beside it, whose value
    changes too, never."""
    from unhindered.progressread import ProgressWatcher
    r = ProgressWatcher(step=10)
    said = []
    r.said.connect(said.append)
    assert r.start(), r.error
    gtk = subprocess.Popen(["/usr/bin/python3", "-c", PROGRESS], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    QTimer.singleShot(6500, app.quit)
    app.exec()
    gtk.wait(5)
    r.stop()
    assert len(said) >= 2 and said == sorted(said) and said[-1] == 100, said
    assert len(said) == len(set(said)), said            # (the slider's values would repeat steps)
    return said


def end_bus(launcher):
    """The accessibility bus ends with its launcher: asked to end, it ends its bus too; whatever is left of its
    process group is ended after (a killed launcher left its bus running after every check)."""
    import os
    import signal
    launcher.terminate()
    try:
        launcher.wait(3)
    except subprocess.TimeoutExpired:
        pass
    try:
        os.killpg(launcher.pid, signal.SIGTERM)
    except ProcessLookupError:
        pass


def main():
    from PySide6.QtCore import QCoreApplication, QTimer
    from PySide6.QtDBus import QDBusConnection, QDBusMessage, QDBusVariant
    launcher = subprocess.Popen(["/usr/libexec/at-spi-bus-launcher", "--launch-immediately"], start_new_session=True,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(1)
    app = QCoreApplication([])
    from unhindered.caret import CaretWatcher
    session = QDBusConnection.sessionBus()

    def enabled(value=None):
        m = QDBusMessage.createMethodCall("org.a11y.Bus", "/org/a11y/bus", "org.freedesktop.DBus.Properties",
                                          "Get" if value is None else "Set")
        m.setArguments(["org.a11y.Status", "IsEnabled"] + ([] if value is None else [QDBusVariant(value)]))
        a = session.call(m, timeout=2000).arguments()
        return a[0].variant() if a and hasattr(a[0], "variant") else (a[0] if a else None)
    enabled(False)
    w = CaretWatcher()
    assert w.start(), w.error
    assert enabled() is True
    seen = []
    w.moved.connect(lambda *r: seen.append(r))
    gtk = subprocess.Popen(["/usr/bin/python3", "-c", GTK], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    got = []
    QTimer.singleShot(3000, lambda: got.append(w.text_at_caret()))     # (while the field is still there)
    boxes = []
    QTimer.singleShot(3200, lambda: boxes.append(w.range_boxes(0, 5)))   # "hello" on the screen
    QTimer.singleShot(5000, app.quit)
    app.exec()
    gtk.wait(5)
    got = got[0] if got else None               # the field's text and the cursor in it (read from the cursor)
    w.stop()
    after = enabled()
    echo_check(app, QTimer)
    focus_moves = focus_check(app, QTimer)
    secret_roles = secret_check(app, QTimer)
    focus_said = focus_reader_check(app, QTimer)
    explored = explore_check(app, QTimer)
    table_check(app, QTimer)
    progress_said = progress_check(app, QTimer)
    end_bus(launcher)
    xs = sorted({r[0] for r in seen})
    assert len(seen) >= 6 and len(xs) >= 4, seen          # several different places along the line
    assert len({r[1] for r in seen}) == 1 and all(r[3] > 5 for r in seen), seen     # one line, a real height
    assert after is False, after                          # the accessibility switch back as it was
    assert boxes and len(boxes[0]) == 1 and boxes[0][0][2] > 5 and boxes[0][0][3] > 5, boxes     # one line, a size
    assert got is not None and got[0] == "hello world this is a test" and 0 <= got[1] <= len(got[0]), got
    print("CARET OK", len(seen), "focus case caret moves:", focus_moves, "password field roles:", secret_roles,
          "said:", focus_said, "explored:", [x[1] for x in explored],
          "progress said:", progress_said)


if __name__ == "__main__":
    main()
