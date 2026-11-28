"""Watch mode: keep validating a folder while an interface runs.

Interface work is iterative: the sender changes a mapping, sends
again, and someone has to check the new file by hand. Watch mode
polls a folder, validates each new or changed HL7 file as it
lands (against a custom profile, a built-in profile, or the
structural checks), and prints what it found with a timestamp.
Unchanged files are not re-reported. It runs until Ctrl+C and
exits 0 on a clean stop: it is a monitor, not a CI gate, so
findings are reported, not turned into an exit code.
"""
from __future__ import annotations

import os
import time
from dataclasses import dataclass, field

from .parser import split_messages
from .validate import validate_message

EXTENSIONS = (".hl7", ".txt", ".dat", ".msg")


@dataclass
class FileResult:
    path: str
    total: int = 0
    bad: int = 0
    lines: list[str] = field(default_factory=list)
    error: str | None = None


class Watcher:
    """Stateful folder scanner: each poll reports only the files
    that are new or whose content signature changed."""

    def __init__(self, folder: str, profile: dict | None = None):
        self.folder = folder
        self.profile = profile or {}
        self._seen: dict[str, tuple[int, int]] = {}

    def _signatures(self) -> dict[str, tuple[int, int]]:
        sigs: dict[str, tuple[int, int]] = {}
        for name in sorted(os.listdir(self.folder)):
            if not name.lower().endswith(EXTENSIONS):
                continue
            path = os.path.join(self.folder, name)
            if not os.path.isfile(path):
                continue
            try:
                st = os.stat(path)
            except OSError:
                continue
            sigs[path] = (st.st_mtime_ns, st.st_size)
        return sigs

    def check_file(self, path: str) -> FileResult:
        result = FileResult(path=path)
        try:
            with open(path, encoding="utf-8", errors="replace") as fh:
                msgs = split_messages(fh.read())
        except OSError as exc:
            result.error = f"cannot read file: {exc}"
            return result
        if not msgs:
            result.error = "no HL7 messages found"
            return result
        for msg in msgs:
            result.total += 1
            findings = validate_message(msg, self.profile)
            errors = [f for f in findings if f.severity == "error"]
            if errors:
                result.bad += 1
            for finding in findings:
                result.lines.append(
                    f"{os.path.basename(path)} "
                    f"{msg.control_id or '?'}: {finding}")
        return result

    def poll(self) -> list[FileResult]:
        current = self._signatures()
        changed = [p for p, sig in current.items()
                   if self._seen.get(p) != sig]
        self._seen = current
        return [self.check_file(p) for p in changed]


def watch(folder: str, profile: dict | None = None,
          interval: float = 2.0, cycles: int | None = None,
          emit=print) -> int:
    """Poll until Ctrl+C (or `cycles` polls, for tests/automation).
    Returns 0 on a clean stop."""
    watcher = Watcher(folder, profile)
    emit(f"watching {folder} every {interval:g}s "
         "(Ctrl+C to stop)")
    done = 0
    try:
        while cycles is None or done < cycles:
            for result in watcher.poll():
                stamp = time.strftime("%H:%M:%S")
                name = os.path.basename(result.path)
                if result.error:
                    emit(f"[{stamp}] {name}: error: {result.error}")
                    continue
                for line in result.lines:
                    emit(f"[{stamp}] {line}")
                emit(f"[{stamp}] {name}: {result.total} message(s), "
                     f"{result.bad} with errors")
            done += 1
            if cycles is None or done < cycles:
                time.sleep(interval)
    except KeyboardInterrupt:
        emit("watch stopped")
    return 0
