"""Frame-exact shot timing for the 24 fps export and its review."""

FPS = 24


def frame_count(shot):
    return (shot["end"] - shot["start"]) * FPS


def camera_tick(frame, count):
    return frame * 71 / max(1, count - 1)


def speech_spacing(shot_index, count, spare):
    """Spend available seconds on seeing the detail and natural sentence breaks.

    Keep the opening immediate. Wait for the detail push or final reveal only
    where this leaves room for the complete approved reading in its own shot.
    """
    slack = max(0., spare)
    lead = min((0., .65, .85)[min(shot_index, 2)], slack * .35)
    pause = min(.4, (slack - lead) / count) if count > 1 else 0.
    return lead, pause
