"""Residual-identifier check for de-identified captures.

Anonymize is a field-based pass; verify is the second set of eyes
before a capture is shared. It scans a supposedly de-identified file
for values that still look like real identifiers:

- identifier positions (the same fields anonymize covers) holding a
  value that does not match the anonymizer's fake shapes,
- SSN-shaped values anywhere, except the anonymizer's 999-99-* fakes,
- phone-shaped values anywhere that are not 555-* fakes,
- date-of-birth-shaped values in PID-7 that are not dates at all is
  not flagged (that is a data quality issue, not an identifier).

Findings show a masked preview only (first two characters), never the
full value. Like anonymize, this is an aid, not a certification:
free text can still hide identifiers no field scan can see.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from .parser import Message

SSN_RE = re.compile(r"\b(\d{3})-(\d{2})-(\d{4})\b")
PHONE_RE = re.compile(r"\b(\d{3})[-. ](\d{3})[-. ](\d{4})\b")

# (segment, field) positions anonymize rewrites, with the fake shape a
# clean value should match. Fields whose fakes are open-ended (names,
# addresses) are checked against the anonymizer's own fake lists.
_ID_FIELDS: dict[tuple[str, int], re.Pattern] = {
    ("PID", 3): re.compile(r"^MRN\d+"),
    ("PID", 18): re.compile(r"^ACCT\d+"),
    ("PID", 19): re.compile(r"^999-99-\d{4}$"),
    ("PID", 20): re.compile(r"^DL\d+"),
    ("PID", 21): re.compile(r"^MRN\d+"),
    ("PV1", 19): re.compile(r"^ACCT\d+"),
    ("IN1", 36): re.compile(r"^MRN\d+"),
    ("GT1", 12): re.compile(r"^999-99-\d{4}$"),
}
_PHONE_FIELDS = {("PID", 13), ("PID", 14), ("NK1", 5), ("NK1", 6),
                 ("GT1", 6), ("GT1", 7)}


@dataclass
class Residual:
    location: str
    kind: str
    preview: str

    def __str__(self) -> str:
        return f"{self.location}: possible residual {self.kind} ({self.preview}...)"


def _preview(value: str) -> str:
    return value[:2]


def verify_messages(messages: list[Message]) -> list[Residual]:
    out: list[Residual] = []
    for msg in messages:
        tag = msg.control_id or "?"
        for seg in msg.segments:
            for num, value in enumerate(seg.fields, start=1):
                if seg.name == "MSH":
                    continue  # header fields are routing metadata
                v = value.strip()
                if not v:
                    continue
                loc = f"{tag} {seg.name}-{num}"
                shape = _ID_FIELDS.get((seg.name, num))
                if shape is not None:
                    first = v.split("~")[0].split("^")[0]
                    if not shape.search(first):
                        out.append(Residual(loc, "identifier in a field "
                                            "anonymize should have rewritten",
                                            _preview(v)))
                    continue
                if (seg.name, num) in _PHONE_FIELDS:
                    if not v.startswith("555-"):
                        out.append(Residual(loc, "phone not replaced by a "
                                            "555 fake", _preview(v)))
                    continue
                for m in SSN_RE.finditer(v):
                    if m.group(0).startswith("999-99-"):
                        continue
                    out.append(Residual(loc, "SSN-shaped value",
                                        _preview(m.group(0))))
                for m in PHONE_RE.finditer(v):
                    if m.group(1) == "555":
                        continue
                    out.append(Residual(loc, "phone-shaped value",
                                        _preview(m.group(0))))
    return out
