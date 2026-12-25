"""Help pages: a short page per menu page, in unhindered/help/<language>/<file>.html, with a picture of that page in
unhindered/help/shots/<language>/<look>/<file>.png (and <file>-<n>.png per part) (made by tools/make_help_shots.py). English is used when a language has
no page of its own. Shown in the app by ui/helpview.py (F1, or the Help button)."""
from pathlib import Path

HERE = Path(__file__).resolve().parent / "help"
INDEX = "index"


def file_name(page):
    """A menu page's internal name -> its help file's name ("Face & mouth" -> "face-mouth")."""
    return "-".join("".join(ch.lower() if ch.isalnum() else " " for ch in page).split()) or INDEX


def path(page, language="en"):
    """The help page for a menu page (None or "" = the overview) in this language, else in English; None if none."""
    name = file_name(page) if page else INDEX
    for lang in (language, "en"):
        p = HERE / lang / (name + ".html")
        if p.exists():
            return p
    return None
