"""Gesture names and the face gesture rules (no MediaPipe import: the settings window uses these)."""

GESTURES = ("Open_Palm", "Closed_Fist", "Pointing_Up", "Thumb_Up", "Thumb_Down", "Victory", "ILoveYou")
HAND_EXTRA = (("Point_Left", "Point_Right", "Point_Down", "OK", "Pinch", "Rock", "Call_Me", "Gun")
              + tuple("Fingers_%d" % n for n in range(6)))
DOUBLE_GAP = 0.7           # in a row: the longest pause between two of a gesture (unless set or trained)
FORMING = 0.5               # a click face gesture at this share of its threshold pauses the pointer
# face gesture -> (blendshape score function, threshold)
FACE = {
    "Brows_Up": (lambda b: b["browInnerUp"], 0.5),
    "Frown": (lambda b: (b["browDownLeft"] + b["browDownRight"]) / 2, 0.4),
    "Kiss": (lambda b: b["mouthPucker"], 0.6),
    "Smile": (lambda b: (b["mouthSmileLeft"] + b["mouthSmileRight"]) / 2, 0.6),
    # wink: one eye shut, the other open (a blink shuts both)
    "Wink_Left": (lambda b: b["eyeBlinkLeft"] - b["eyeBlinkRight"], 0.4),
    "Wink_Right": (lambda b: b["eyeBlinkRight"] - b["eyeBlinkLeft"], 0.4),
    "Mouth_Left": (lambda b: b["mouthLeft"], 0.5),
    "Mouth_Right": (lambda b: b["mouthRight"], 0.5),
    # the upper lip lifted on both sides (MediaPipe's own reading; the face model has no class for it)
    "Teeth": (lambda b: b.get("mouthUpperUpLeft", 0.0) + b.get("mouthUpperUpRight", 0.0), 0.7),
    # these too are MediaPipe's readings. One eyebrow: how far it is up beyond twice the other (raising both reaches at
    # most 1.7 times: never read as one)
    "Brow_Left_Up": (lambda b: 2 * max(b.get("browOuterUpLeft", 0.0) - 2 * b.get("browOuterUpRight", 0.0), 0.0), 0.15),
    "Brow_Right_Up": (lambda b: 2 * max(b.get("browOuterUpRight", 0.0) - 2 * b.get("browOuterUpLeft", 0.0), 0.0), 0.15),
    "Lip_Up": (lambda b: b.get("mouthShrugLower", 0.0), 0.4),
    "Lips_In": (lambda b: b.get("mouthRollLower", 0.0) + b.get("mouthRollUpper", 0.0), 0.5),
    # the eyes, far to a side (reading a screen stays below these lines)
    "Look_Left": (lambda b: (b.get("eyeLookOutLeft", 0.0) + b.get("eyeLookInRight", 0.0)) / 2, 0.8),
    "Look_Right": (lambda b: (b.get("eyeLookInLeft", 0.0) + b.get("eyeLookOutRight", 0.0)) / 2, 0.7),
    "Look_Up": (lambda b: b.get("eyeLookUpLeft", 0.0) + b.get("eyeLookUpRight", 0.0), 0.4),
    "Look_Down": (lambda b: (b.get("eyeLookDownLeft", 0.0) + b.get("eyeLookDownRight", 0.0)) / 2, 0.8),
}
LOOKS = ("Look_Left", "Look_Right", "Look_Up", "Look_Down")
HAND = GESTURES + HAND_EXTRA + tuple("%s_%s" % (s, g) for s in ("Left", "Right") for g in GESTURES + HAND_EXTRA)
ALL = HAND + tuple(FACE)
DOUBLES = tuple(n + "_x2" for n in tuple(FACE) + GESTURES + HAND_EXTRA)
MAX_REPEAT = 5                  # a gesture counts up to five times in a row: "Kiss_x2" (twice) .. "Kiss_x5"


def repeat_of(name):
    """'Kiss_x3' -> ('Kiss', 3); 'Kiss' -> ('Kiss', 1)."""
    base, sep, n = name.rpartition("_x")
    if sep and base and n.isdigit() and int(n) >= 2:
        return base, int(n)
    return name, 1


def repeats(names):
    """'<name>_x2' .. '<name>_x5' for each name, by count (all twice, then all three times ...)."""
    return tuple("%s_x%d" % (n, k) for k in range(2, MAX_REPEAT + 1) for n in names)


def needs_hands(names):
    """Do these gesture names (also repeated ones, "_x2" ..) need the hand recogniser (~9 ms per frame)?"""
    return any(repeat_of(n)[0] in HAND for n in names)


# Per expression, where it counts (profile thr_<name>): a threshold the person sets, since how strongly an expression
# can be made says nothing about where it should start to count. With a face model the
# value is the expression's strength: 0 = relaxed, 1 = as strong as in your face recording; without one the
# blendshape score of FACE. Defaults from two face recordings + 33 min of normal use (offline replay): singles
# 82-100% (Smile 57-96%), ~1.9 false per minute, mostly frown/winks/smile.
FACE_THR = {"Brows_Up": 0.5, "Frown": 0.7, "Kiss": 0.5, "Smile": 0.6, "Wink_Left": 0.6, "Wink_Right": 0.6,
            "Mouth_Left": 0.5, "Mouth_Right": 0.5, "Teeth": 0.7,
            "Brow_Left_Up": 0.15, "Brow_Right_Up": 0.15, "Lip_Up": 0.4, "Lips_In": 0.5,
            "Look_Left": 0.8, "Look_Right": 0.7, "Look_Up": 0.4, "Look_Down": 0.8}
LET_GO = 0.8                # an expression that is on stays on down to this share of its threshold (no flicker)
# Which expressions may be on together (some pairs should combine, others exclude each other, e.g. a wink wins over a
# frown; configurable). Profile face_rules, strings "A>B" (A wins: B is ignored while A is
# on), "A~B" (not both: the stronger), "A|B" (not both: the clearly stronger, neither when about equal, as in a
# blink). Pairs without a rule can be on together (e.g. eyebrows + open mouth). Defaults: what looked alike in the
# recordings (a wink read as frown 95-100% and pulls the mouth corner; kiss and mouth-right read as each other).
RULE_KINDS = {">": "wins over", "~": "or (the stronger one)", "|": "or (neither when about equal)"}
BOTH_RATIO = 1.3            # "A|B": the stronger must be this many times the other, else neither
DEFAULT_RULES = ["Wink_Left>Frown", "Wink_Right>Frown", "Wink_Left>Mouth_Left", "Wink_Right>Mouth_Right",
                 "Wink_Right>Mouth_Left", "Wink_Right>Smile", "Wink_Left|Wink_Right", "Kiss~Mouth_Right", "Wink_Right>Teeth"]
# a wink or the mouth pulled aside lifts the other eyebrow a little; both eyebrows are not one; looking far to a
# side lowers the brows (and coming back reads as a frown for a moment: AFTER_WIN_S)
NEW_RULES = ["Brows_Up>Brow_Left_Up", "Brows_Up>Brow_Right_Up", "Wink_Right>Brow_Left_Up", "Wink_Left>Brow_Right_Up",
             "Mouth_Right>Brow_Left_Up", "Mouth_Left>Brow_Right_Up", "Look_Down>Frown", "Look_Left>Frown", "Look_Right>Frown",
             "Look_Up>Frown"]
DEFAULT_RULES += NEW_RULES
AFTER_WIN_S = 0.4           # "A>B": B that starts while A is on, or this soon after, stays ignored until it lets go


def parse_rule(rule):
    """'Wink_Left>Frown' -> ('Wink_Left', '>', 'Frown'), or None if it is not a valid rule."""
    for k in RULE_KINDS:
        a, sep, b = str(rule).partition(k)
        if sep and a in FACE and b in FACE and a != b:
            return a, k, b
    return None


def apply_rules(on, strength, rules):
    """Face expressions over their threshold -> (the ones that count, {dropped: why}). All rules look at the
    same set (the order of the rules does not matter)."""
    keep, why = set(on), {}
    for r in rules:
        p = parse_rule(r)
        if p is None:
            continue
        a, k, b = p
        if a not in on or b not in on:
            continue
        sa, sb = strength.get(a, 0.0), strength.get(b, 0.0)
        if k == ">":
            lose = [b]
        elif k == "~":
            lose = [b] if sa >= sb else [a]
        else:
            lose = [b] if sa >= BOTH_RATIO * sb else [a] if sb >= BOTH_RATIO * sa else [a, b]
        for x in lose:
            keep.discard(x)
            why[x] = r
    return keep, why
