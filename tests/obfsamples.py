"""Sample Open Board Format files for the import checks (run_all and app_pages share them; importing run_all
in app_pages would install its fakes)."""
import json


def obf_samples(folder):
    """Two small Open Board Format files written as the format describes them (a .obf and a .obz with two linked
    boards): for the import checks."""
    import zipfile
    folder.mkdir(parents=True, exist_ok=True)
    big = {"format": "open-board-0.1", "id": "big", "name": "Big", "locale": "nl",
           "buttons": [{"id": "b%d" % i, "label": "w%d" % i} for i in range(56)],
           "grid": {"rows": 7, "columns": 8, "order": [["b%d" % (r * 8 + c) for c in range(8)] for r in range(7)]}}
    (folder / "big.obf").write_text(json.dumps(big))
    home = {"format": "open-board-0.1", "id": "home", "name": "Home", "locale": "en-US",
            "buttons": [{"id": "1", "label": "hi", "vocalization": "Hello there"},
                        {"id": "2", "label": "food", "load_board": {"path": "boards/food.obf"}},
                        {"id": "3", "label": "away", "load_board": {"name": "Remote", "url": "http://example.org/x"}},
                        {"id": "4", "label": "Clear", "action": ":clear"},
                        {"id": "5", "label": "secret", "hidden": True},
                        {"id": "6", "label": "gap", "action": ":space"}],
            "grid": {"rows": 2, "columns": 3, "order": [["1", "2", "3"], ["4", "5", "6"]]},
            "images": [{"id": "i1", "url": "http://example.org/picture.png"}]}
    food = {"format": "open-board-0.1", "id": "food", "name": "Food", "locale": "en",
            "buttons": [{"id": "a", "label": "apple"}, {"id": "b", "label": "back", "load_board": {"id": "home"}}],
            "grid": {"rows": 1, "columns": 2, "order": [["a", "b"]]}}
    with zipfile.ZipFile(folder / "set.obz", "w") as z:
        z.writestr("manifest.json", json.dumps({"format": "open-board-0.1", "root": "boards/home.obf",
                                                "paths": {"boards": {"home": "boards/home.obf",
                                                                     "food": "boards/food.obf"}}}))
        z.writestr("boards/home.obf", json.dumps(home))
        z.writestr("boards/food.obf", json.dumps(food))
    (folder / "not.obf").write_text("{\"hello\": 1}")
    return folder
