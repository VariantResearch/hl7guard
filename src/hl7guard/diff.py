"""Field-level diff between two messages, or two captures.

Segments are matched in order per segment name; fields are compared
positionally. The output is deliberately short: segment, field, old, new.
That is the report an analyst wants when a vendor build changes output.
"""
from __future__ import annotations

from dataclasses import dataclass

from .parser import Message


@dataclass
class Difference:
    location: str
    old: str
    new: str

    def __str__(self) -> str:
        return f"{self.location}: {self.old!r} -> {self.new!r}"


def diff_messages(a: Message, b: Message) -> list[Difference]:
    diffs: list[Difference] = []
    names: list[str] = []
    for msg in (a, b):
        for seg in msg.segments:
            if seg.name not in names:
                names.append(seg.name)
    for name in names:
        segs_a = a.segments_named(name)
        segs_b = b.segments_named(name)
        for i in range(max(len(segs_a), len(segs_b))):
            prefix = f"{name}[{i + 1}]" if max(len(segs_a), len(segs_b)) > 1 else name
            if i >= len(segs_a):
                diffs.append(Difference(prefix, "<absent>", "<present>"))
                continue
            if i >= len(segs_b):
                diffs.append(Difference(prefix, "<present>", "<absent>"))
                continue
            sa, sb = segs_a[i], segs_b[i]
            for num in range(1, max(len(sa.fields), len(sb.fields)) + 1):
                va, vb = sa.get(num), sb.get(num)
                if va != vb:
                    diffs.append(Difference(f"{prefix}-{num}", va, vb))
    return diffs


def diff_captures(a: list[Message], b: list[Message]) -> dict[str, list[Difference]]:
    """Match messages by MSH-10 control ID when present, else by position.

    Matching rules, in order:
    - A message with a control ID only ever matches a message on the
      other side with the same control ID. It is never paired
      positionally with a different message just because one sits at
      the same index: that pairing invented field differences between
      unrelated messages and hid the real finding, which is that the
      message is missing from the other capture.
    - Duplicate control IDs pair in order (first with first, second
      with second). Each message on the B side is consumed at most
      once, so a single B message can never satisfy two A messages.
    - A message with no control ID falls back to position: the
      still-unmatched B message at the same index, if there is one.
    Anything left unmatched is reported at message level as present
    on one side and absent on the other.
    """
    out: dict[str, list[Difference]] = {}
    # Queue of B indices per control ID, in capture order, so
    # duplicates pair in order instead of collapsing into one entry.
    by_id_b: dict[str, list[int]] = {}
    for j, mb in enumerate(b):
        if mb.control_id:
            by_id_b.setdefault(mb.control_id, []).append(j)
    used: set[int] = set()
    pairs: dict[int, int] = {}  # A index -> B index

    # Pass 1: control ID matches.
    for i, ma in enumerate(a):
        if not ma.control_id:
            continue
        queue = by_id_b.get(ma.control_id) or []
        while queue and queue[0] in used:
            queue.pop(0)
        if queue:
            j = queue.pop(0)
            pairs[i] = j
            used.add(j)

    # Pass 2: positional fallback, only for messages with no ID.
    for i, ma in enumerate(a):
        if ma.control_id or i in pairs:
            continue
        if i < len(b) and i not in used:
            pairs[i] = i
            used.add(i)

    for i, ma in enumerate(a):
        key = ma.control_id or f"msg-{i + 1}"
        j = pairs.get(i)
        if j is None:
            entry = [Difference("message", "<present>", "<absent>")]
            out.setdefault(key, []).extend(entry)
            continue
        d = diff_messages(ma, b[j])
        if d:
            # Duplicate IDs share one output key; append, never drop.
            out.setdefault(key, []).extend(d)
    for j, mb in enumerate(b):
        if j not in used:
            key = mb.control_id or f"msg-{j + 1}"
            entry = [Difference("message", "<absent>", "<present>")]
            out.setdefault(key, []).extend(entry)
    return out
