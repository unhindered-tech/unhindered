"""Saying what has the focus, as a screen reader does: when the keyboard focus moves to a button, a field, a menu item or
a list item, its name, its kind, its value and its state are said ("Save, button"; "Name, edit, Anna"; "Bold, check
box, checked"); when another window comes in front, its title.

Where it comes from: Windows' UI Automation for other programs (platforms/winuia.py, asked on its own thread), the
accessibility interface AT-SPI on Linux (asked with dbus-send: Qt's D-Bus cannot read its state lists), and Qt's own
accessibility interface for this app's own windows (asking those through the system would make the app wait for
itself). Password fields: never their value. Nothing is stored or logged."""
import re
import subprocess

from .i18n import tr

# AT-SPI states (StateType numbers: bit n of the state words)
CHECKED, ENABLED, EXPANDABLE, EXPANDED, SENSITIVE, CHECKABLE, PRESSED = 4, 8, 9, 10, 24, 41, 20
PASSWORD_ROLE = 40                              # (AT-SPI ROLE_PASSWORD_TEXT)
CHECK_ROLES = {7, 8, 44, 45, 62}                # (check box, check menu item, radio button, radio menu item, toggle)
LONGEST_VALUE = 200                             # (a field's text is said up to this many letters)


def describe(info):
    """{name, role, value, checked, expanded, enabled, password} -> the words to say ("" for nothing). checked /
    expanded: True, False or None (does not apply)."""
    if not info:
        return ""
    words = []
    name = " ".join(str(info.get("name") or "").split())
    role = " ".join(str(info.get("role") or "").split())
    value = "" if info.get("password") else " ".join(str(info.get("value") or "").split())
    if len(value) > LONGEST_VALUE:
        value = value[:LONGEST_VALUE].rsplit(" ", 1)[0] + " …"
    if info.get("level"):
        role = tr("heading level %d") % info["level"]
    for part in (name, role, value if value != name else ""):
        if part:
            words.append(part)
    if info.get("items") is not None:
        words.append(tr("%d items") % info["items"] if info["items"] != 1 else tr("1 item"))
    if info.get("rows") is not None:
        words.append(tr("%d rows, %d columns") % (info["rows"], info.get("columns") or 0))
    if info.get("checked") is not None:
        words.append(tr("checked") if info["checked"] else tr("not checked"))
    if info.get("expanded") is not None:
        words.append(tr("expanded") if info["expanded"] else tr("collapsed"))
    if info.get("enabled") is False:
        words.append(tr("unavailable"))
    return ", ".join(words)


def key_of(info):
    """What tells one focused thing from another (a new focus is said; the same one again is not)."""
    return info.get("key") if info else None


# --- this app's own windows (Qt) -------------------------------------------------------------------------------------
QT_ROLES = {"Button": "button", "CheckBox": "check box", "RadioButton": "radio button", "ComboBox": "combo box",
            "EditableText": "edit", "Slider": "slider", "SpinBox": "spin box", "List": "list", "ListItem": "list item",
            "PageTab": "tab", "MenuItem": "menu item", "Table": "table", "Cell": "cell", "Link": "link",
            "Dialog": "dialog", "ToolBar": "tool bar", "Tree": "tree", "TreeItem": "tree item", "ScrollBar": "scroll bar",
            "ProgressBar": "progress bar", "ButtonMenu": "menu button", "ButtonDropDown": "menu button",
            "StaticText": "text", "Window": "window"}


def role_word(english):
    """A kind of control in the app's language (the table above is translated where shown)."""
    return tr(english) if english else ""


def qt_info(widget):
    """What a widget of this app is, through Qt's accessibility interface (as a screen reader would ask it)."""
    from PySide6.QtGui import QAccessible
    if widget is None:
        return None
    a = QAccessible.queryAccessibleInterface(widget)
    if a is None or not a.isValid():
        return None
    role = QT_ROLES.get(a.role().name, "")
    state = a.state()
    checkable = bool(state.checkable)
    value = ""
    if a.role().name in ("EditableText", "ComboBox", "SpinBox", "Slider"):
        value = a.text(QAccessible.Value) or ""
    return {"key": ("qt", id(widget)), "name": a.text(QAccessible.Name) or "", "role": role_word(role),
            "value": value, "checked": bool(state.checked) if checkable else None,
            "expanded": (bool(state.expanded) if state.expanded or state.collapsed else None),
            "enabled": not bool(state.disabled), "password": bool(state.passwordEdit)}


# --- Linux: AT-SPI ----------------------------------------------------------------------------------------------------
def atspi_info(address, service, path, run=subprocess.run):
    """What an object in another program is (service, path from its focus event). Four quick questions with dbus-send;
    called on a thread of its own (a program may answer slowly)."""
    def call(*method):
        try:
            r = run(["dbus-send", "--bus=" + address, "--print-reply", "--dest=" + service, path] + list(method),
                    capture_output=True, text=True, timeout=1)
        except (OSError, subprocess.SubprocessError):
            return ""
        return r.stdout if r.returncode == 0 else ""

    def prop(interface, name):
        got = call("org.freedesktop.DBus.Properties.Get", "string:" + interface, "string:" + name)
        m = re.search(r'variant\s+(?:string\s+"(.*)"|double\s+(\S+))', got, re.S)
        return (m.group(1) if m.group(1) is not None else m.group(2)) if m else ""

    words = [int(x) for x in re.findall(r"uint32\s+(\d+)", call("org.a11y.atspi.Accessible.GetState"))]
    bits = sum(w << (32 * i) for i, w in enumerate(words))
    on = lambda n: bool(bits >> n & 1)              # noqa: E731
    role = re.search(r'string\s+"(.*)"', call("org.a11y.atspi.Accessible.GetLocalizedRoleName"))
    number = re.search(r"uint32\s+(\d+)", call("org.a11y.atspi.Accessible.GetRole"))
    number = int(number.group(1)) if number else None
    password = number == PASSWORD_ROLE
    value = ""
    if not password:
        value = prop("org.a11y.atspi.Value", "CurrentValue")
        if not value and on(7) and not on(17):      # (EDITABLE, not MULTI_LINE: a field's text; a document is not read)
            got = re.search(r'string\s+"(.*)"', call("org.a11y.atspi.Text.GetText", "int32:0",
                                                      "int32:%d" % LONGEST_VALUE), re.S)
            value = got.group(1) if got else ""
        try:
            value = ("%g" % float(value)) if value and re.fullmatch(r"-?\d+(\.\d+)?(e-?\d+)?", value) else value
        except ValueError:
            pass
    return {"key": (service, path), "name": prop("org.a11y.atspi.Accessible", "Name"),
            "role": role.group(1) if role else "", "value": value,
            "checked": on(CHECKED) if on(CHECKABLE) or number in CHECK_ROLES else None,
            "expanded": on(EXPANDED) if on(EXPANDABLE) else None,
            "enabled": on(ENABLED) or on(SENSITIVE) if words else None, "password": password, "number": number}
