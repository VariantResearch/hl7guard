"""Draft a validation profile from a real capture.

Writing a profile by hand means guessing what the sender actually
sends. Drafting runs the capture itself through the same counting
the census does, per message type, and emits a profile in exactly
the shape validate.load_profile accepts:

- required_segments: segments present in every message of a type
- required_fields: fields non-empty in at least --min-fill of the
  type's messages (default: all of them), labelled with the share
- allowed_values: fields with at most 8 distinct non-empty values
  across the type's messages, pinned to the values actually seen

MSH fields are structural and are not drafted. The result is a
starting point: review and tighten it before gating CI on it.
"""
from __future__ import annotations

from collections import Counter, defaultdict

from .parser import Message

MAX_ALLOWED_DISTINCT = 8

# Fields the anonymizer treats as identifiers (patient, guarantor,
# next-of-kin, and insurance identifiers, the visit number, order
# numbers). Their values are never pinned as an allowed list: a
# whitelist of real identifiers would flag every new patient.
IDENTIFIER_FIELDS = {
    "PID-3", "PID-5", "PID-6", "PID-7", "PID-9", "PID-11",
    "PID-13", "PID-14", "PID-18", "PID-19", "PID-20", "PID-21",
    "PV1-19", "NK1-2", "NK1-4", "NK1-5", "NK1-6",
    "GT1-3", "GT1-5", "GT1-6", "GT1-7", "GT1-12",
    "IN1-16", "IN1-19", "IN1-36", "OBR-2", "OBR-3",
}


def _looks_like_timestamp(values: set) -> bool:
    return all(v.isdigit() and len(v) >= 12 for v in values)


def draft_profile(messages: list[Message],
                  min_fill: float = 1.0) -> dict:
    """Build a profile dict from messages, grouped by type."""
    by_type: dict[str, list[Message]] = defaultdict(list)
    for msg in messages:
        by_type[msg.msg_type or "?"].append(msg)

    profile: dict[str, dict] = {}
    for msg_type, group in sorted(by_type.items()):
        total = len(group)
        seg_counts: Counter = Counter()
        field_counts: Counter = Counter()
        field_values: dict[str, set] = defaultdict(set)
        for msg in group:
            seen_segments: set[str] = set()
            seen_fields: set[str] = set()
            for seg in msg.segments:
                seen_segments.add(seg.name)
                if seg.name == "MSH":
                    continue
                for num, value in enumerate(seg.fields, start=1):
                    value = value.strip()
                    if value:
                        key = f"{seg.name}-{num}"
                        seen_fields.add(key)
                        field_values[key].add(value)
            seg_counts.update(seen_segments)
            field_counts.update(seen_fields)

        required_segments = [
            name for name, count in seg_counts.items() if count == total
        ]
        # Keep first-seen order for readability.
        ordered: list[str] = []
        for seg in group[0].segments:
            if seg.name in required_segments and seg.name not in ordered:
                ordered.append(seg.name)
        for name in required_segments:
            if name not in ordered:
                ordered.append(name)

        required_fields: dict[str, str] = {}
        allowed_values: dict[str, list] = {}
        for key in sorted(field_counts):
            share = field_counts[key] / total
            if share < min_fill:
                continue
            pct = round(100.0 * share)
            required_fields[key] = (
                f"drafted from capture (present in {pct}% of "
                f"{msg_type} messages)")
            values = field_values[key]
            # Pin a value list only for code-like fields whose
            # values repeat (patient class, value type). Identifier
            # fields and timestamps are never pinned.
            if (key not in IDENTIFIER_FIELDS
                    and not _looks_like_timestamp(values)
                    and len(values) <= MAX_ALLOWED_DISTINCT
                    and len(values) < field_counts[key]):
                allowed_values[key] = sorted(values)
        spec: dict = {"required_segments": ordered,
                      "required_fields": required_fields}
        if allowed_values:
            spec["allowed_values"] = allowed_values
        profile[msg_type] = spec
    return profile


def draft_summary(profile: dict) -> list[str]:
    lines = []
    for msg_type, spec in sorted(profile.items()):
        lines.append(
            f"{msg_type}: {len(spec['required_segments'])} required "
            f"segment(s), {len(spec['required_fields'])} required "
            f"field(s), {len(spec.get('allowed_values', {}))} "
            f"pinned value list(s)")
    return lines
