"""HL7Guard CLI.

Exit codes are the product: 0 = clean, 1 = findings / differences,
2 = usage or file error. That is what makes it usable as a CI gate.

Commands:
  validate  <file|dir> [--profile FILE | --builtin NAME] [--json] [--html FILE]
            builtins: adt_a01, adt_a02, adt_a03, adt_a08, orm_o01, oru_r01
  anonymize <file|dir> [--seed TEXT] [--out DIR]
  diff      <fileA> <fileB> [--json] [--html FILE]
  generate  <file> [--profile FILE | --builtin NAME] [--out DIR]
  census    <file|dir> [--json]
  verify    <file|dir>
  send      <file> --host HOST --port PORT [--timeout SECONDS]
  listen    --port PORT --out FILE [--count N] [--timeout SECONDS]
  gui
  license   [--require TIER]

HL7Guard is open source under the Apache License 2.0 (see
docs/LICENSING.md). Every command is available to everyone, and
no license key is required. The license command prints that
status; it accepts --require for backward compatibility and
always exits 0. The GUI offers the same full operation list.

Fail closed: input that contains no HL7 message (an empty file, a
folder with no message files, plain text that is not HL7) is a usage
error, exit 2, never a clean pass. A CI gate pointed at the wrong
file must go red, not green.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile

from . import __version__
from .anonymize import Anonymizer
from .census import census_messages, census_text
from .diff import diff_captures, diff_messages
from .draft import draft_profile, draft_summary
from .license import TIER_ORDER
from .generate import mutations
from .mllp import Listener, capture_to_file, send_messages
from .parser import parse_message, split_messages
from .report import diff_html, validate_html
from .validate import BUILTIN_PROFILES, load_profile, validate_message
from .verify import verify_messages
from .watch import watch as watch_folder


def _atomic_write(path: str, text: str) -> None:
    """Write text to path atomically: an exclusively created,
    unpredictably named temp file in the same directory, renamed
    into place. A planted file or symlink at a guessed temp name
    is never opened, and a failure leaves no partial output."""
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path) or ".",
                               prefix=".hl7guard-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as fh:
            fh.write(text)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _files(path: str) -> list[str]:
    if os.path.isdir(path):
        return [os.path.join(path, f) for f in sorted(os.listdir(path))
                if f.lower().endswith((".hl7", ".txt", ".dat", ".msg"))]
    return [path]


def _all_messages(path: str) -> list:
    msgs = []
    for f in _files(path):
        with open(f, encoding="utf-8", errors="replace") as fh:
            msgs.extend(split_messages(fh.read()))
    return msgs


def _profile(args) -> dict:
    if getattr(args, "profile", None):
        return load_profile(args.profile)
    if getattr(args, "builtin", None):
        return BUILTIN_PROFILES[args.builtin]
    return {}


def cmd_validate(args) -> int:
    profile = _profile(args)
    total, bad = 0, 0
    report = []
    for f in _files(args.path):
        with open(f, encoding="utf-8", errors="replace") as fh:
            for msg in split_messages(fh.read()):
                total += 1
                findings = validate_message(msg, profile)
                errors = [x for x in findings if x.severity == "error"]
                if errors:
                    bad += 1
                report.append({"file": os.path.basename(f),
                               "control_id": msg.control_id,
                               "type": msg.msg_type,
                               "findings": [str(x) for x in findings]})
    if total == 0:
        print(f"error: no HL7 messages found in {args.path}", file=sys.stderr)
        return 2
    if args.html:
        with open(args.html, "w", encoding="utf-8") as fh:
            fh.write(validate_html(report, total, bad))
        print(f"HTML report written to {args.html}")
    if args.json:
        print(json.dumps({"messages": total, "with_errors": bad, "report": report}, indent=2))
    else:
        for r in report:
            for line in r["findings"]:
                print(f"{r['file']} {r['control_id'] or '?'}: {line}")
        print(f"{total} message(s), {bad} with errors")
    return 1 if bad else 0


def cmd_anonymize(args) -> int:
    anon = Anonymizer(seed=args.seed)
    out_dir = args.out or "."
    # Pre-scan every input before writing anything: a file with no
    # HL7 message fails the whole run, so a mixed folder cannot leave
    # a partial, silently incomplete de-identified set behind.
    loaded = []
    for f in _files(args.path):
        with open(f, encoding="utf-8", errors="replace") as fh:
            msgs = split_messages(fh.read())
        if not msgs:
            print(f"error: no HL7 messages found in {f}", file=sys.stderr)
            return 2
        loaded.append((f, msgs))
    if not loaded:
        print(f"error: no HL7 messages found in {args.path}", file=sys.stderr)
        return 2
    # Decide every output path before writing anything, and refuse
    # the collisions that destroy data. The default output is the
    # working directory under the input's own name, so the obvious
    # invocation from the input's folder would otherwise truncate
    # the original capture. De-identification must never eat its
    # input, and replacing an existing output must be explicit.
    force = getattr(args, "force", False)
    planned = []
    for f, msgs in loaded:
        out_path = os.path.join(out_dir, os.path.basename(f))
        # realpath, not abspath: an output directory that is a
        # symlink or alias of the input's directory names the same
        # file, and replacing the input is refused even with
        # --force.
        if os.path.realpath(out_path) == os.path.realpath(f):
            print(f"error: anonymizing {f} would overwrite the input "
                  "file itself; pass --out DIR to write somewhere else",
                  file=sys.stderr)
            return 2
        if os.path.exists(out_path) and not force:
            print(f"error: {out_path} already exists; pass --force "
                  "to replace it", file=sys.stderr)
            return 2
        planned.append((f, msgs, out_path))
    os.makedirs(out_dir, exist_ok=True)
    count = 0
    for f, msgs, out_path in planned:
        text = "".join(anon.anonymize(msg).to_hl7() for msg in msgs)
        count += len(msgs)
        _atomic_write(out_path, text)
        print(f"{f} -> {out_path}")
    print(f"{count} message(s) anonymized (seeded, consistent across files)")
    return 0


def cmd_diff(args) -> int:
    a = _all_messages(args.a)
    b = _all_messages(args.b)
    if not a or not b:
        empty = args.a if not a else args.b
        print(f"error: no HL7 messages found in {empty}", file=sys.stderr)
        return 2
    if len(a) == 1 and len(b) == 1:
        diffs = diff_messages(a[0], b[0])
        result = {"message": [str(d) for d in diffs]}
    else:
        result = {k: [str(d) for d in v] for k, v in diff_captures(a, b).items()}
    if getattr(args, "html", None):
        with open(args.html, "w", encoding="utf-8") as fh:
            fh.write(diff_html(result))
        print(f"HTML report written to {args.html}")
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        for key, lines in result.items():
            for line in lines:
                print(f"{key}: {line}")
        total = sum(len(v) for v in result.values())
        print(f"{total} difference(s)")
    any_diff = any(result.values())
    return 1 if any_diff else 0


def cmd_generate(args) -> int:
    profile = _profile(args)
    out_dir = args.out or "."
    os.makedirs(out_dir, exist_ok=True)
    with open(args.file, encoding="utf-8", errors="replace") as fh:
        msgs = split_messages(fh.read())
    if not msgs:
        print("no message found", file=sys.stderr)
        return 2
    made = 0
    for label, mutated in mutations(msgs[0], profile or None):
        out_path = os.path.join(out_dir, f"{label}.hl7")
        with open(out_path, "w", encoding="utf-8", newline="") as fh:
            fh.write(mutated.to_hl7())
        print(out_path)
        made += 1
    print(f"{made} edge-case message(s) generated")
    return 0


def cmd_census(args) -> int:
    msgs = _all_messages(args.path)
    if not msgs:
        print(f"error: no HL7 messages found in {args.path}", file=sys.stderr)
        return 2
    census = census_messages(msgs)
    if args.json:
        print(json.dumps(census, indent=2))
    else:
        print(census_text(census))
    return 0


def cmd_draft_profile(args) -> int:
    if not 0 < args.min_fill <= 1.0:
        print("error: --min-fill must be above 0 and at most 1.0",
              file=sys.stderr)
        return 2
    msgs = _all_messages(args.path)
    if not msgs:
        print(f"error: no HL7 messages found in {args.path}", file=sys.stderr)
        return 2
    profile = draft_profile(msgs, min_fill=args.min_fill)
    text = json.dumps(profile, indent=2)
    for line in draft_summary(profile):
        print(line)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as fh:
            fh.write(text + "\n")
        print(f"draft profile written to {args.out} from "
              f"{len(msgs)} message(s); review it before gating CI on it")
    else:
        print(text)
    return 0


def cmd_watch(args) -> int:
    if not os.path.isdir(args.folder):
        print(f"error: {args.folder} is not a folder", file=sys.stderr)
        return 2
    profile = _profile(args)
    return watch_folder(args.folder, profile, interval=args.interval)


def cmd_verify(args) -> int:
    msgs = _all_messages(args.path)
    if not msgs:
        print(f"error: no HL7 messages found in {args.path}", file=sys.stderr)
        return 2
    findings = verify_messages(msgs)
    for finding in findings:
        print(str(finding))
    if findings:
        print(f"{len(findings)} possible residual identifier(s) in "
              f"{len(msgs)} message(s)")
        return 1
    print(f"no residual identifiers found in {len(msgs)} message(s)")
    return 0


def cmd_send(args) -> int:
    msgs = _all_messages(args.file)
    if not msgs:
        print(f"error: no HL7 messages found in {args.file}", file=sys.stderr)
        return 2
    results = send_messages(msgs, args.host, args.port, timeout=args.timeout)
    for result in results:
        print(str(result))
    accepted = sum(1 for r in results if r.code in ("AA", "CA"))
    print(f"{accepted}/{len(msgs)} message(s) accepted")
    return 0 if accepted == len(msgs) else 1


def cmd_listen(args) -> int:
    listener = Listener(args.port, count=args.count)
    listener.start()
    print(f"listening on port {args.port} "
          f"({'until ' + str(args.count) + ' message(s)' if args.count else 'until stopped'}); "
          "Ctrl+C to stop", flush=True)
    try:
        listener.join(timeout=args.timeout)
    except KeyboardInterrupt:
        pass
    listener.stop()
    listener.join(timeout=5)
    written = capture_to_file(listener, args.out)
    print(f"{written} message(s) captured to {args.out}")
    return 0


def cmd_gui(args) -> int:
    from .gui import launch
    return launch()


def cmd_license(args) -> int:
    print("license: HL7Guard is open source under the Apache "
          "License 2.0; no license key is required and every "
          "feature is available.")
    return 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="hl7guard", description=__doc__)
    p.add_argument("--version", action="version",
                   version=f"hl7guard {__version__}")
    sub = p.add_subparsers(dest="cmd", required=True)

    v = sub.add_parser("validate")
    v.add_argument("path")
    v.add_argument("--profile")
    v.add_argument("--builtin", choices=sorted(BUILTIN_PROFILES))
    v.add_argument("--json", action="store_true")
    v.add_argument("--html")
    v.set_defaults(fn=cmd_validate)

    a = sub.add_parser("anonymize")
    a.add_argument("path")
    a.add_argument("--seed", default="hl7guard-default-seed")
    a.add_argument("--out")
    a.add_argument("--force", action="store_true",
                   help="replace output files that already exist "
                        "(an output that is the input file itself is "
                        "always refused)")
    a.set_defaults(fn=cmd_anonymize)

    d = sub.add_parser("diff")
    d.add_argument("a")
    d.add_argument("b")
    d.add_argument("--json", action="store_true")
    d.add_argument("--html")
    d.set_defaults(fn=cmd_diff)

    g = sub.add_parser("generate")
    g.add_argument("file")
    g.add_argument("--profile")
    g.add_argument("--builtin", choices=sorted(BUILTIN_PROFILES))
    g.add_argument("--out")
    g.set_defaults(fn=cmd_generate)

    cen = sub.add_parser("census")
    cen.add_argument("path")
    cen.add_argument("--json", action="store_true")
    cen.set_defaults(fn=cmd_census)

    dr = sub.add_parser("draft-profile")
    dr.add_argument("path")
    dr.add_argument("--out")
    dr.add_argument("--min-fill", type=float, default=1.0,
                    help="field must be non-empty in this share of a "
                         "type's messages to be required (default 1.0)")
    dr.set_defaults(fn=cmd_draft_profile)

    w = sub.add_parser("watch")
    w.add_argument("folder")
    w.add_argument("--profile")
    w.add_argument("--builtin", choices=sorted(BUILTIN_PROFILES))
    w.add_argument("--interval", type=float, default=2.0,
                   help="seconds between polls (default 2)")
    w.set_defaults(fn=cmd_watch)

    ver = sub.add_parser("verify")
    ver.add_argument("path")
    ver.set_defaults(fn=cmd_verify)

    snd = sub.add_parser("send")
    snd.add_argument("file")
    snd.add_argument("--host", required=True)
    snd.add_argument("--port", type=int, required=True)
    snd.add_argument("--timeout", type=float, default=10.0)
    snd.set_defaults(fn=cmd_send)

    lis = sub.add_parser("listen")
    lis.add_argument("--port", type=int, required=True)
    lis.add_argument("--out", required=True)
    lis.add_argument("--count", type=int)
    lis.add_argument("--timeout", type=float, default=300.0)
    lis.set_defaults(fn=cmd_listen)

    gui_parser = sub.add_parser("gui")
    gui_parser.set_defaults(fn=cmd_gui)

    lic = sub.add_parser("license")
    lic.add_argument("--require", choices=sorted(TIER_ORDER),
                     help="accepted for backward compatibility; "
                          "every tier is available, so this exits 0")
    lic.set_defaults(fn=cmd_license)

    args = p.parse_args(argv)
    try:
        return args.fn(args)
    except (OSError, ValueError) as e:
        # Missing or unreadable files, a directory where a file was
        # expected, and malformed profile JSON are usage errors under
        # the exit code contract, not crashes with a traceback.
        print(f"error: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
