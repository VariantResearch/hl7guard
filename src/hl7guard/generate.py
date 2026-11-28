"""Edge-case test message generation from a known-good message.

Each mutation is labelled, so a test run can say exactly which bad input
produced which receiver behaviour. Mutations are deep copies; the source
message is never changed.
"""
from __future__ import annotations

import copy

from .parser import Message


def mutations(msg: Message, profile: dict | None = None) -> list[tuple[str, Message]]:
    out: list[tuple[str, Message]] = []
    spec = {}
    if profile:
        spec = profile.get(msg.msg_type) or profile.get("*") or {}

    for seg_name in spec.get("required_segments", []):
        if seg_name == "MSH":
            continue
        m = copy.deepcopy(msg)
        m.segments = [s for s in m.segments if s.name != seg_name]
        if len(m.segments) != len(msg.segments):
            out.append((f"missing_segment_{seg_name}", m))

    for path in spec.get("required_fields", {}):
        seg_name, _, num = path.partition("-")
        m = copy.deepcopy(msg)
        seg = m.segment(seg_name.strip())
        if seg is not None and seg.get(int(num)):
            seg.set(int(num), "")
            out.append((f"empty_field_{path}", m))

    for path, allowed in spec.get("allowed_values", {}).items():
        seg_field, _, _comp = path.partition(".")
        seg_name, _, num = seg_field.partition("-")
        m = copy.deepcopy(msg)
        seg = m.segment(seg_name.strip())
        if seg is not None and allowed:
            bad = "ZZZ-INVALID"
            seg.set(int(num), bad)
            out.append((f"bad_value_{path}", m))

    # Generic mutations that need no profile
    m = copy.deepcopy(msg)
    pid = m.segment("PID")
    if pid is not None and pid.get(7):
        pid.set(7, "not-a-date")
        out.append(("bad_datatype_PID-7", m))
    m = copy.deepcopy(msg)
    msh = m.segment("MSH")
    if msh is not None:
        msh.set(9, "XXX^Z99")
        out.append(("unknown_message_type", m))
    return out
