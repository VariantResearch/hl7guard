"""Capture census: what is actually in a set of HL7 messages.

Interface documentation usually starts from a spec the sender claims
to follow. A census starts from the traffic itself: how many messages,
of which types, carrying which segments, over what time window, and
which fields are reliably populated. That is the document a build or
a migration should be checked against.
"""
from __future__ import annotations

from collections import Counter

from .parser import Message


def census_messages(messages: list[Message]) -> dict:
    by_type: Counter = Counter()
    segments: Counter = Counter()
    field_fill: Counter = Counter()
    senders: Counter = Counter()
    receivers: Counter = Counter()
    stamps: list[str] = []
    for msg in messages:
        by_type[msg.msg_type or "?"] += 1
        msh = msg.segment("MSH")
        if msh:
            if msh.get(3):
                senders[msh.get(3)] += 1
            if msh.get(5):
                receivers[msh.get(5)] += 1
            if msh.get(7):
                stamps.append(msh.get(7))
        seen_fields: set[str] = set()
        for seg in msg.segments:
            segments[seg.name] += 1
            for num, value in enumerate(seg.fields, start=1):
                if value.strip():
                    seen_fields.add(f"{seg.name}-{num}")
        for key in seen_fields:
            field_fill[key] += 1
    total = len(messages)
    return {
        "messages": total,
        "by_type": dict(by_type.most_common()),
        "segments": dict(segments.most_common()),
        "senders": dict(senders.most_common()),
        "receivers": dict(receivers.most_common()),
        "first_timestamp": min(stamps) if stamps else None,
        "last_timestamp": max(stamps) if stamps else None,
        "field_fill": {
            key: {"present": count,
                  "pct": round(100.0 * count / total, 1) if total else 0.0}
            for key, count in sorted(field_fill.items())
        },
    }


def census_text(census: dict) -> str:
    lines = [f"{census['messages']} message(s)"]
    if census["first_timestamp"]:
        lines.append(f"window: {census['first_timestamp']} to {census['last_timestamp']}")
    lines.append("by type:")
    for key, count in census["by_type"].items():
        lines.append(f"  {key}: {count}")
    lines.append("segments:")
    for key, count in census["segments"].items():
        lines.append(f"  {key}: {count}")
    if census["senders"]:
        lines.append("senders (MSH-3): " + ", ".join(
            f"{k} x{v}" for k, v in census["senders"].items()))
    if census["receivers"]:
        lines.append("receivers (MSH-5): " + ", ".join(
            f"{k} x{v}" for k, v in census["receivers"].items()))
    lines.append("field fill (share of messages where the field is non-empty):")
    for key, info in census["field_fill"].items():
        lines.append(f"  {key}: {info['pct']}%")
    return "\n".join(lines)
