"""Combinations: gestures in steps, one step after another ("then"), each step one or more gestures at the same time
("and"). Written flat: steps joined by ">" and the gestures of a step by "+", e.g.

    Brows_Up_x5>Frown_x3>Smile+Wink_Left+Rock

= raise the eyebrows 5 times, then frown 3 times, then smile, wink left and show a rock sign together. A step cannot
contain steps of its own (no nesting): any order of "and" and "then" reads as one list of steps.

Each gesture of a step may have its own count ("_x3": that many in a row) and hold time ("@1.5": on without a break
for that long). A hold time at the very end ("A>B@2") is the hold of the whole combination (bindings.held_of), as
before; it means the same thing: the last step held that long.

- A step is done when all its gestures are on at once (a counted one is on from the moment its count is reached until
  that gesture lets go; in a step of several, a short flicker of GAP_S is bridged); the last step must stay on for
  CONFIRM_S. Two plain hand gestures in one step must be on different hands (needs "Hands to look for: two"); other
  gestures simply on together.
- Steps may flow into each other: the next step's gestures may come while the previous step is still letting go. A
  gesture of the next step that was not in the previous one counts only when it started after the previous step was
  done (so "A then B" is not the same as "A and B"); a gesture in both steps may simply stay on (keep the mouth open
  from one step to the next) or start again. A next step that only leaves gestures out ("A + B, then A") is done when
  one of the left-out gestures has gone.
- The next step must start within SEQ_S: the time runs from when the previous step was done and nothing of it (apart
  from the gestures the steps share) is on any more, and from the last moment a new gesture of the next step was on
  (so a count of frowns may take its time). Then the combination starts over.
- The combination is on while its last step stays on.
While a combination is under way, the gestures of its remaining steps do not also act on their own bindings (nor the
gestures of a first step with several, while two or more of them are on); a gesture a combination used stays that way
until it has gone, also when the combination did not finish (no late action of its own when it is left on). The first
step's own bindings still act when it is a single gesture (it cannot know what follows).
"""
import collections
import itertools

from .gesturenames import HAND, repeat_of

THEN, WITH, HELD = ">", "+", "@"
SEQ_S = 1.5         # the next step must start this soon after the previous one went away
GAP_S = 0.3         # a step of several gestures: one that flickers away for less than this still counts
CONFIRM_S = 0.25    # the last step on this long before the combination is (a brief flash of a shape is not)
MOSTLY_S = 0.3      # a gesture seen in MOSTLY of the frames of this long counts as on in a combination, even before
MOSTLY = 0.6        # it is confirmed: a fist misread as another shape now and then still counts
MOMENT_S = 0.6      # a moment (a heard voice command, a nod / shake: on for 0.15 s) counts as on this long in a
                    # combination: else it could never be a last step (on CONFIRM_S) nor meet the gestures of its step


def single(name):
    """A gesture a combination can be made of: one gesture (bindings.single), not a dwell (a click of its own)."""
    from .bindings import single as one
    return one(name) and repeat_of(name)[0] != "Dwell"


def moment(name):
    """A trigger that is on only for a moment when it happens (MOMENT_S)."""
    base = repeat_of(name)[0]
    return base.startswith("Say:") or base in ("Nod", "Shake") or "_Turn_" in base and base.startswith("Marker_")


def item(text):
    """'Kiss_x2@1.5' -> ('Kiss_x2', 1.5); 'Kiss' -> ('Kiss', 0.0); not a gesture (or a nod held) -> None."""
    from .bindings import HOLD_MAX_S, HOLD_MIN_S, holdable
    g, sep, s = text.partition(HELD)
    hold = 0.0
    if sep:
        try:
            hold = float(s)
        except ValueError:
            return None
        if not HOLD_MIN_S <= hold <= HOLD_MAX_S or not holdable(g):
            return None
    return (g, hold) if single(g) else None


def parse(trigger):
    """'Rock>Kiss_x2+Smile@1' -> [[('Rock', 0.0)], [('Kiss_x2', 0.0), ('Smile', 1.0)]]; a single gesture or not a
    valid combination -> None."""
    if not isinstance(trigger, str) or (THEN not in trigger and WITH not in trigger):
        return None
    steps = []
    for part in trigger.split(THEN):
        step = [item(x) for x in part.split(WITH)]
        if not step or None in step:
            return None
        steps.append(step)
    if sum(len(s) for s in steps) < 2:
        return None
    for step in steps:                          # the same gesture twice in one step means nothing
        if len({g for g, _ in step}) < len(step):
            return None
    return steps


def join(steps):
    """The inverse of parse(): steps of (gesture, hold) -> the trigger name."""
    def one(g, hold):
        return g if not hold else "%s%s%g" % (g, HELD, round(float(hold), 2))
    return THEN.join(WITH.join(one(g, h) for g, h in step) for step in steps)


def is_combo(trigger):
    return parse(trigger) is not None


def parts(trigger):
    """The gestures in it (with their counts, without hold times)."""
    steps = parse(trigger)
    return {g for step in steps for g, _ in step} if steps else set()


def describe(trigger, name):
    """name: describe() of a single gesture."""
    from .i18n import tr

    def one(g, hold):
        return name(g) + (tr(", held %g s") % hold if hold else "")
    return tr(", then ").join(" + ".join(one(g, h) for g, h in step) for step in parse(trigger))


class Combos:
    """Per frame: which bound combinations are on, and which gestures they take for themselves."""

    def __init__(self):
        self.state = {}                         # trigger -> its progress (see _step)
        self.since = {}                         # gesture -> since when it is on without a break (hold times)
        self.last = {}                          # (trigger, step, gesture) -> last time it counted as on
        self.seen_log = collections.deque()     # (time, raw names) of the last MOSTLY_S
        self.moments = {}                       # moment trigger -> until when it counts as on (MOMENT_S)

    def __call__(self, combos, on, hands, now, repeats=frozenset(), seen=frozenset()):
        """combos: bound combination triggers; on: trigger names on now; hands: per hand the set of its names;
        repeats: counted gestures on now ("Kiss_x2": its count reached, still on; from gestures.py, not mapped);
        seen: gestures on now, raw (to know when a step's gestures went away).
        -> (combinations on, gesture names to drop from on and from the events)."""
        for n in on:
            if moment(n):
                self.moments[n] = now + MOMENT_S
        self.moments = {n: t for n, t in self.moments.items() if t > now}
        lit = set(on) | set(repeats) | self._mostly(seen, now) | set(self.moments)
        for n in list(self.since):
            if n not in lit:
                del self.since[n]
        for n in lit:
            self.since.setdefault(n, now)
        alive = set(on) | set(seen) | {repeat_of(r)[0] for r in repeats} | set(self.moments)
        out, take = set(), set()
        for t in combos:
            steps = parse(t)
            if steps is None:
                continue
            s = self.state.setdefault(t, _fresh())
            s["keep"] = {g for g in s["keep"] if g in alive}
            o, k = self._step(t, steps, s, lit, hands, alive, now)
            if o:
                out.add(t)
            take |= k | s["keep"]
        for t in list(self.state):
            if t not in combos:
                del self.state[t]
        if len(self.last) > 200:
            self.last = {k: v for k, v in self.last.items() if now - v <= GAP_S}
        return out, take

    def expected(self):
        """The gestures of the steps combinations wait for now: a later step whose previous step was done, or the
        last step of one that is on (bare names: "Key:h", "Kiss")."""
        out = set()
        for t, s in self.state.items():
            steps = parse(t)
            if steps is None:
                continue
            i = len(steps) - 1 if s["active"] else s["idx"]
            if i > 0:
                out |= {repeat_of(g)[0] for g, _ in steps[i]}
        return out

    def _mostly(self, seen, now):
        """Gestures seen in at least MOSTLY of the frames of the last MOSTLY_S (with that much history)."""
        log = self.seen_log
        log.append((now, frozenset(seen)))
        while log and now - log[0][0] > MOSTLY_S:
            log.popleft()
        if len(log) < 3 or now - log[0][0] < 0.8 * MOSTLY_S:
            return set()
        counts = collections.Counter(n for _, names in log for n in names)
        return {n for n, k in counts.items() if k >= MOSTLY * len(log) and n in seen}

    def _on(self, t, i, step, lit, hands, now):
        """Is step i on now (all its gestures, flickers bridged, hold times kept, two hand gestures on two hands)?"""
        ok = True
        for g, hold in step:
            on = g in lit and now - self.since.get(g, now) >= hold
            key = (t, i, g)
            if on:
                self.last[key] = now
            elif len(step) == 1 or now - self.last.get(key, -1e9) > GAP_S:
                ok = False
        if not ok:
            return False
        plain_hands = [g for g, _ in step if g in HAND and repeat_of(g)[1] == 1]
        if len(plain_hands) >= 2:               # each on its own hand
            return any(all(g in hands[j] for g, j in zip(plain_hands, pick))
                       for pick in itertools.permutations(range(len(hands)), len(plain_hands)))
        return True

    def _step(self, t, steps, s, lit, hands, alive, now):
        last = len(steps) - 1
        if s["active"]:
            if self._on(t, last, steps[last], lit, hands, now):
                return True, _bases(steps[last])
            self._reset(s, steps, alive)
            return False, set()
        i = s["idx"]
        new = set()
        if i > 0:                               # waiting for step i, step i - 1 done at s["done"]
            prev, cur = {g for g, _ in steps[i - 1]}, {g for g, _ in steps[i]}
            new = cur - prev if cur != prev else cur        # (the same step again: everything starts again)
            left = prev - cur
            if _base_names(new) & alive or _base_names(left) & alive:
                s["ref"] = now                  # still letting go of the previous step, or the next one forming
            if now - s["ref"] > SEQ_S:          # did not come (or stopped coming): start over
                self._reset(s, steps, alive)
                return False, set()
        ready = self._on(t, i, steps[i], lit, hands, now)
        if ready and i > 0:
            fresh = all(self.since.get(g, -1e9) > s["done"] for g in new)
            ready = fresh and (bool(new) or not _base_names(left) & alive)
        if ready:
            if i == last:
                s.setdefault("lit", now)
                if now - s["lit"] >= CONFIRM_S or all(g.startswith("Key:") for g, _ in steps[i]):
                    # (keys and switches do not flicker: a quick tap of the last key acts at once)
                    s["active"] = True
                    s.pop("lit")
                    return True, _bases(steps[i])
                return False, _bases(steps[i]) if i > 0 or len(steps[i]) > 1 else set()
            if i > 0 or len(steps[i]) > 1:      # a used step stays taken until it goes away
                s["keep"] |= _bases(steps[i])
            s.update(idx=i + 1, done=now, ref=now)
            return False, set().union(*(_bases(st) for st in steps[i + 1:]))
        s.pop("lit", None)
        if i > 0:
            return False, set().union(*(_bases(st) for st in steps[i:]))
        on_now = [g for g, _ in steps[0] if g in lit]
        return False, (_bases(steps[0]) if len(steps[0]) > 1 and len(on_now) >= 2 else set())

    def _reset(self, s, steps, alive):
        """Start over; what the combination took and is still on stays taken until it goes away (a single first
        step was never taken: its own bindings act)."""
        used = set().union(*(_bases(st) for st in steps[1:]))
        if len(steps[0]) > 1:
            used |= _bases(steps[0])
        keep = s["keep"] | (used & alive)
        s.clear()
        s.update(_fresh(), keep=keep)


def _fresh():
    return {"idx": 0, "done": None, "ref": None, "active": False, "keep": set()}


def _base_names(names):
    return {repeat_of(g)[0] for g in names} | set(names)


def _bases(step):
    return _base_names(g for g, _ in step)
