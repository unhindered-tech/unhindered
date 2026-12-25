"""Training one gesture (the map area offers it for an untrained gesture: 1. centred, 2. follow the dot (not for
doubles), 3. free movement; gestures that cannot be done that way, like both eyes closed, are sound assisted).
plan(gesture) -> the steps for the recording window (ui/facerec.py) and its protocol:
- an expression (also open mouth and the try-out ones): held at the centre 3x, then while following a slow and a fast
  dot, then while moving freely. The 8 built expressions are stored as "face_moving" (the face model learns from them,
  safe-zone maps included); the others as "gesture_train" (gesturemaps.py makes their detector and map).
- a double: 4x at the centre, then once with the head at each edge mark ("doubles": doubles.py learns its timing).
- the eyes far to a side: 6x at the centre (the eyes cannot follow a dot meanwhile).
- a head movement (nod, shake, flicks): 3x at the centre, then once with the head at each edge ("gesture_train").
- eyes closed: 4x at the centre and then while moving freely, cued by beeps (you can't see the screen).
Steps are (name, seconds, pace); paces: ready / rest (relax), centre, slow / fast (follow the dot), free, left /
right / up / down (head at that edge).
"""

from .gesturenames import LOOKS

HEAD_MOVES = ("Nod", "Shake", "Flick_Left", "Flick_Right", "Flick_Up", "Flick_Down")
EYES_SHUT = ("Eyes_Closed",)
HOLD_S, REST_S = 3.0, 3.0
READY_S = 6.0            # before a part with another task (follow the dot, move freely): time to read what is next


def kind(gesture):
    if gesture.endswith("_x2"):
        return "double"
    if gesture in HEAD_MOVES:
        return "head"
    if gesture in EYES_SHUT:
        return "eyes"
    if gesture in LOOKS:
        return "look"
    return "expression"


def plan(gesture):
    """-> (steps, protocol, sound): sound = cue the steps with beeps (the eyes are closed)."""
    k = kind(gesture)
    relax = lambda pace="rest", s=REST_S: ("relax", s, pace)
    steps = [relax("ready", READY_S)]
    if k == "double":                           # doubles and nod/shake can be done looking at a point
        for _ in range(4):
            steps += [(gesture, HOLD_S, "centre"), relax()]
        for edge in ("left", "right", "up", "down"):
            steps += [relax(edge, 3.0), (gesture, HOLD_S, edge)]
        return steps, "doubles", False
    if k == "head":
        for _ in range(3):
            steps += [(gesture, HOLD_S, "centre"), relax()]
        for edge in ("left", "right", "up", "down"):
            steps += [relax(edge, 3.0), (gesture, HOLD_S, edge)]
        return steps, "gesture_train", False
    if k == "look":                             # (the eyes cannot follow a dot meanwhile)
        for _ in range(6):
            steps += [(gesture, HOLD_S, "centre"), relax()]
        return steps, "gesture_train", False
    if k == "eyes":
        for _ in range(4):
            steps += [(gesture, HOLD_S, "centre"), relax()]
        steps[-1] = relax("ready", READY_S)
        steps += [(gesture, 8.0, "free"), relax()]
        return steps, "gesture_train", True
    for _ in range(3):
        steps += [(gesture, HOLD_S, "centre"), relax()]
    steps.pop()                                 # (the explanation before the dot takes the place of the last rest)
    for secs, pace in ((10.0, "slow"), (8.0, "fast"), (10.0, "free")):
        steps += [relax("ready", READY_S), (gesture, secs, pace)]
    steps.append(relax())
    from .facemodel import GESTURES as MODELLED          # (the face model learns these from face_moving)
    return steps, ("face_moving" if gesture in MODELLED else "gesture_train"), False
