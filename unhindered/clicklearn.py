"""unhindered --learn-clicks: learn how your head moves when you open your mouth to click.

Learns from clicks in real use: ~/.local/share/unhindered/clicks.csv, written while "Keep a
click log" (Mouth tab) is on. No camera needed. The recordings in ~/.local/share/unhindered/sessions
are shown for comparison only (a model learned from them did not fit real desktop clicks):
  - pop games: every mouth opening (pose just before it opened vs at its widest),
  - --collect guided: "head" vs "head + mouth open" at the same dot,
  - --collect split: eyes on the red dot with mouth closed vs open (head kept still).
Fits on the real-use clicks, per unit of openness, dyaw and dpitch = base + a * yaw + b * pitch
(yaw/pitch relative to the calibrated centre), shows the leave-one-out result next to "no correction" and the calibrated
shift, and saves the model to calibration.toml (click_* keys) when it does better than both.
The running tracker picks it up when calibration.toml changes.
"""
import csv
import json
import shutil
import time

import numpy as np

from .cli import CLICKLOG
from .collect import SESSIONS
from .config import CALIBRATION, load_calibration, load_config, save_calibration
from .mouthcal import MouthModel

MIN_CLICKS = 30


def _load(d):
    m = json.loads((d / "meta.json").read_text())
    z = np.load(d / "frames.npz")
    return m, {k: z[k] for k in z.files}


def clicks(mm, freeze):
    """(yaw before, pitch before, openness, dyaw, dpitch) per mouth opening found in the sessions."""
    rows, used = [], []
    for d in sorted(SESSIONS.iterdir()) if SESSIONS.exists() else []:
        try:
            m, f = _load(d)
        except (OSError, ValueError, KeyError):
            continue
        n0 = len(rows)
        proto = m.get("protocol", "guided")
        P, t, J = f["pose"], f["t"], f["mouth"]
        if proto == "game" and m.get("game") == "pop":
            mo = f["mouth_open"]
            for s in np.where((mo[1:] >= freeze) & (mo[:-1] < freeze))[0] + 1:
                e = s
                while e + 1 < len(mo) and mo[e + 1] >= freeze:
                    e += 1
                pk, a = s + np.argmax(mo[s:e + 1]), max(s - 2, 0)
                if np.isfinite(P[[a, pk], :2]).all():
                    rows.append((P[a, 0], P[a, 1], min(mo[pk], 1.0), *(P[pk, :2] - P[a, :2])))
        elif proto == "guided":
            by = {}
            for s in m["steps"]:
                k = (t >= s["t_space"]) & (t <= s["t_end"])
                if k.any():
                    by.setdefault(tuple(map(round, s["dot_px"])), {})[s["kind"]] = (P[k, :2].mean(0), J[k].mean())
            for v in by.values():
                if "head" in v and "head_mouth" in v:
                    (y, p), _ = v["head"]
                    o = min(mm.openness(v["head_mouth"][1], y, p), 1.0)
                    if o >= freeze:
                        rows.append((y, p, o, *(v["head_mouth"][0] - v["head"][0])))
        elif proto == "split":
            tr = {}
            for s in m["steps"]:
                if s["kind"] in ("eyes", "mouth"):
                    k = (t >= s["t_start"]) & (t <= s["t_end"])
                    if k.any():
                        tr.setdefault(s["trial"], {})[s["kind"]] = (P[k, :2].mean(0), J[k].mean())
            for v in tr.values():
                if "eyes" in v and "mouth" in v:
                    (y, p), _ = v["eyes"]
                    o = min(mm.openness(v["mouth"][1], y, p), 1.0)
                    if o >= freeze:         # label by the mouth itself: once the user forgot to open it
                        rows.append((y, p, o, *(v["mouth"][0] - v["eyes"][0])))
        if len(rows) > n0:
            used.append("%s (%s, %d)" % (d.name, m.get("game", proto), len(rows) - n0))
    return np.array(rows).reshape(-1, 5), used


def desktop(cal):
    """Clicks from real use (CLICKLOG, written when "Keep a click log" is on), same columns as
    clicks() plus the calibrated centre at the time of each click."""
    rows = []
    if CLICKLOG.exists():
        with open(CLICKLOG) as f:
            for r in csv.DictReader(f):
                try:
                    v = [float(r[k]) for k in ("yaw0", "pitch0", "open_peak", "yaw_peak", "pitch_peak")]
                    cy, cp = float(r["centre_yaw"]), float(r["centre_pitch"])
                except (KeyError, ValueError):
                    continue
                rows.append((v[0], v[1], min(v[2], 1.0), v[3] - v[0], v[4] - v[1], cy, cp))
    return np.array(rows).reshape(-1, 7)


def fit(a):
    """a: rows (yaw, pitch, openness, dyaw, dpitch, centre yaw, centre pitch)."""
    A = np.c_[np.ones(len(a)), a[:, 0] - a[:, 5], a[:, 1] - a[:, 6]] * a[:, 2:3]
    return A, np.linalg.lstsq(A, a[:, 3:5], rcond=None)[0]     # 3x2: rows base, yaw, pitch


def run():
    cal, freeze = load_calibration(), load_config()["mouth_freeze"]
    mm = MouthModel(cal)
    if not mm.ready:
        print("unhindered: no mouth calibration yet: run the calibration first")
        return
    rec, used = clicks(mm, freeze)
    rec = np.c_[rec, np.tile([cal["centre_yaw"], cal["centre_pitch"]], (len(rec), 1))]
    a = desktop(cal)
    print("unhindered: %d clicks from real use (%s), %d from recordings (%s)" % (
        len(a), CLICKLOG, len(rec), ", ".join(used) or "none"))
    # recordings are only a comparison: there you see the cursor and steer against the movement
    # (pop: pitch +0.0 per click), on the desktop the pointer holds still (centre: +1.6..+3.4)
    if len(a) < MIN_CLICKS:
        print("need %d clicks from real use to learn from: switch on \"Keep a click log\" (Face & mouth page) "
              "and use the pointer as usual; run this again later" % MIN_CLICKS)
        return
    A, c = fit(a)
    d = a[:, 3:5]
    loo = np.zeros_like(d)
    for i in range(len(a)):
        k = np.arange(len(a)) != i
        loo[i] = A[i] @ fit(a[k])[1]
    calib = np.array([np.array(mm.shift(y, p)) * o for y, p, o in a[:, :3]])
    err = lambda pred, k=slice(None): float(np.median(np.hypot(*(d[k] - pred[k]).T)))
    down = a[:, 1] - a[:, 6] <= np.percentile(a[:, 1] - a[:, 6], 33)
    print("head movement left per click (median degrees; all / head down third):")
    res = {}
    preds = [("no correction", np.zeros_like(d)), ("calibration (wide open)", calib),
             ("learned (leave-one-out)", loo)]
    if len(rec) >= MIN_CLICKS:
        preds.append(("learned from recordings", A @ fit(rec)[1]))
    for name, pred in preds:
        res[name] = err(pred)
        print("  %-26s %.2f / %.2f" % (name, res[name], err(pred, down)))
    if res["learned (leave-one-out)"] >= min(res["no correction"], res["calibration (wide open)"]):
        print("learned model is not better: calibration.toml not changed")
        return
    for j, dname in enumerate(("dyaw", "dpitch")):
        for i, term in enumerate(("base", "yaw", "pitch")):
            cal["click_%s_%s" % (dname, term)] = float(c[i, j])
    backup = CALIBRATION.with_name(CALIBRATION.name + ".bak-" + time.strftime("%Y%m%d-%H%M%S"))
    shutil.copy2(CALIBRATION, backup)
    save_calibration(cal)
    print("saved to %s (backup %s): per unit openness dyaw = %+.2f %+.3f*yaw %+.3f*pitch, "
          "dpitch = %+.2f %+.3f*yaw %+.3f*pitch" % (CALIBRATION, backup.name, *c[:, 0], *c[:, 1]))
