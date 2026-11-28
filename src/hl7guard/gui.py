"""Desktop GUI for HL7Guard (Tkinter, standard library only).

The same operations as the CLI, for people who would rather click
than type: validate, anonymize, diff, generate, census, and verify.
HL7Guard is open source under the Apache License 2.0, so every
operation is offered to everyone with no license key, through the
headless `run_operation` below; the window is only a front end
for it.

Launch with `hl7guard gui` or the `hl7guard-gui` script.
"""
from __future__ import annotations

import io
import json
import os
import tempfile
from contextlib import redirect_stdout

from .anonymize import Anonymizer
from .census import census_messages, census_text
from .diff import diff_captures, diff_messages
from .draft import draft_profile, draft_summary
from .generate import mutations
from .parser import split_messages
from .validate import BUILTIN_PROFILES, load_profile, validate_message
from .verify import verify_messages

try:  # Optional viewer/editor add-on: present only in builds
    # that included it (build_release.py --viewer).
    from . import viewer as _viewer
    VIEWER_AVAILABLE = True
except ImportError:
    _viewer = None
    VIEWER_AVAILABLE = False

OPERATIONS = ("validate", "anonymize", "diff", "generate", "census", "verify",
              "draft_profile")

# Kept as a name for older imports: there is no separate free
# operation list any more, because the whole product is open.
FREE_OPERATIONS = OPERATIONS


def visible_operations(info=None) -> tuple:
    """What the window offers. HL7Guard is open source, so the
    full operation list is always offered; the argument is
    accepted (and ignored) for backward compatibility with code
    that passed a license record."""
    return OPERATIONS


def _atomic_write(path: str, text: str) -> None:
    """Write text to path atomically: an exclusively created,
    unpredictably named temp file in the same directory, renamed
    into place, so a planted file or symlink at a guessed temp
    name is never opened."""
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


def _load(path: str):
    msgs = []
    for f in _files(path):
        with open(f, encoding="utf-8", errors="replace") as fh:
            msgs.extend(split_messages(fh.read()))
    return msgs


def run_operation(op: str, cfg: dict) -> tuple[int, str]:
    """Run one operation headlessly. Returns (exit_code, output)."""
    out = io.StringIO()
    with redirect_stdout(out):
        code = _run(op, cfg)
    return code, out.getvalue()


def _run(op: str, cfg: dict) -> int:
    path = cfg.get("path", "")
    if op in ("validate", "anonymize"):
        msgs = _load(path)
        if not msgs:
            print(f"error: no HL7 messages found in {path}")
            return 2
        if op == "validate":
            profile = {}
            if cfg.get("profile"):
                profile = load_profile(cfg["profile"])
            elif cfg.get("builtin"):
                profile = BUILTIN_PROFILES[cfg["builtin"]]
            bad = 0
            for msg in msgs:
                findings = validate_message(msg, profile)
                errors = [f for f in findings if f.severity == "error"]
                if errors:
                    bad += 1
                for f in findings:
                    print(f"{msg.control_id or '?'}: {f}")
            print(f"{len(msgs)} message(s), {bad} with errors")
            return 1 if bad else 0
        anon = Anonymizer(seed=cfg.get("seed") or "hl7guard-default-seed")
        out_dir = cfg.get("out") or "."
        # Same rule as the CLI: an output that is the input file
        # itself is refused, so the window cannot eat an original.
        # The comparison resolves symlinks, so an output folder
        # that aliases the input's folder is refused too.
        for f in _files(path):
            out_path = os.path.join(out_dir, os.path.basename(f))
            if os.path.realpath(out_path) == os.path.realpath(f):
                print(f"error: anonymizing {f} would overwrite the "
                      "input file itself; choose another output folder")
                return 2
        os.makedirs(out_dir, exist_ok=True)
        for f in _files(path):
            with open(f, encoding="utf-8", errors="replace") as fh:
                fmsgs = split_messages(fh.read())
            out_path = os.path.join(out_dir, os.path.basename(f))
            text = "".join(anon.anonymize(msg).to_hl7() for msg in fmsgs)
            _atomic_write(out_path, text)
            print(f"{f} -> {out_path}")
        print(f"{len(msgs)} message(s) anonymized")
        return 0

    if op == "diff":
        a, b = _load(path), _load(cfg.get("path_b", ""))
        if not a or not b:
            print("error: no HL7 messages found in one of the inputs")
            return 2
        if len(a) == 1 and len(b) == 1:
            result = {"message": [str(d) for d in diff_messages(a[0], b[0])]}
        else:
            result = {k: [str(d) for d in v]
                      for k, v in diff_captures(a, b).items()}
        total = 0
        for key, lines in result.items():
            for line in lines:
                print(f"{key}: {line}")
                total += 1
        print(f"{total} difference(s)")
        return 1 if total else 0
    if op == "generate":
        msgs = _load(path)
        if not msgs:
            print(f"error: no HL7 messages found in {path}")
            return 2
        profile = {}
        if cfg.get("profile"):
            profile = load_profile(cfg["profile"])
        elif cfg.get("builtin"):
            profile = BUILTIN_PROFILES[cfg["builtin"]]
        out_dir = cfg.get("out") or "."
        os.makedirs(out_dir, exist_ok=True)
        made = 0
        for label, mutated in mutations(msgs[0], profile or None):
            out_path = os.path.join(out_dir, f"{label}.hl7")
            with open(out_path, "w", encoding="utf-8", newline="") as fh:
                fh.write(mutated.to_hl7())
            print(out_path)
            made += 1
        print(f"{made} edge-case message(s) generated")
        return 0
    if op == "census":
        msgs = _load(path)
        if not msgs:
            print(f"error: no HL7 messages found in {path}")
            return 2
        print(census_text(census_messages(msgs)))
        return 0
    if op == "draft_profile":
        msgs = _load(path)
        if not msgs:
            print(f"error: no HL7 messages found in {path}")
            return 2
        profile = draft_profile(msgs)
        for line in draft_summary(profile):
            print(line)
        out_dir = cfg.get("out") or "."
        os.makedirs(out_dir, exist_ok=True)
        out_path = os.path.join(out_dir, "draft_profile.json")
        with open(out_path, "w", encoding="utf-8") as fh:
            fh.write(json.dumps(profile, indent=2) + "\n")
        print(f"draft profile written to {out_path}; "
              "review it before gating CI on it")
        return 0
    if op == "verify":
        msgs = _load(path)
        if not msgs:
            print(f"error: no HL7 messages found in {path}")
            return 2
        findings = verify_messages(msgs)
        for finding in findings:
            print(str(finding))
        if findings:
            print(f"{len(findings)} possible residual identifier(s)")
            return 1
        print(f"no residual identifiers found in {len(msgs)} message(s)")
        return 0
    print(f"error: unknown operation {op}")
    return 2


def launch() -> int:
    import tkinter as tk
    from tkinter import filedialog, scrolledtext

    root = tk.Tk()
    root.title("HL7Guard")
    root.geometry("880x660")

    tk.Label(root, text="License: Apache License 2.0 (open source); "
                        "no license key required",
             anchor="w").pack(fill="x", padx=10, pady=(10, 2))

    path_var = tk.StringVar()
    pathb_var = tk.StringVar()
    seed_var = tk.StringVar(value="hl7guard-default-seed")
    out_var = tk.StringVar()
    builtin_var = tk.StringVar(value="")
    profile_var = tk.StringVar()
    op_var = tk.StringVar(value="validate")

    def row(label):
        frame = tk.Frame(root)
        frame.pack(fill="x", padx=10, pady=3)
        tk.Label(frame, text=label, width=16, anchor="w").pack(side="left")
        return frame

    f = row("File or folder")
    tk.Entry(f, textvariable=path_var).pack(side="left", fill="x", expand=True)
    tk.Button(f, text="File...",
              command=lambda: path_var.set(
                  filedialog.askopenfilename() or path_var.get())
              ).pack(side="left", padx=4)
    tk.Button(f, text="Folder...",
              command=lambda: path_var.set(
                  filedialog.askdirectory() or path_var.get())
              ).pack(side="left")

    f = row("Operation")
    for op in visible_operations():
        tk.Radiobutton(f, text=op, variable=op_var, value=op).pack(side="left")

    if VIEWER_AVAILABLE:
        f = row("Viewer add-on")
        tk.Button(f, text="Open viewer / editor for the file above",
                  command=lambda: _viewer.open_viewer(root, path_var.get())
                  ).pack(side="left")

    if "diff" in visible_operations():
        f = row("Second file (diff)")
        tk.Entry(f, textvariable=pathb_var).pack(
            side="left", fill="x", expand=True)
        tk.Button(f, text="File...",
                  command=lambda: pathb_var.set(
                      filedialog.askopenfilename() or pathb_var.get())
                  ).pack(side="left", padx=4)

    f = row("Builtin profile")
    tk.OptionMenu(f, builtin_var, "", *sorted(BUILTIN_PROFILES)).pack(side="left")
    tk.Label(f, text="or profile file:").pack(side="left", padx=(12, 2))
    tk.Entry(f, textvariable=profile_var).pack(side="left", fill="x", expand=True)
    tk.Button(f, text="File...",
              command=lambda: profile_var.set(
                  filedialog.askopenfilename() or profile_var.get())
              ).pack(side="left", padx=4)

    f = row("Seed (anonymize)")
    tk.Entry(f, textvariable=seed_var).pack(side="left", fill="x", expand=True)
    tk.Label(f, text="Output folder:").pack(side="left", padx=(12, 2))
    tk.Entry(f, textvariable=out_var, width=28).pack(side="left")
    tk.Button(f, text="Folder...",
              command=lambda: out_var.set(
                  filedialog.askdirectory() or out_var.get())
              ).pack(side="left", padx=4)

    status = tk.Label(root, text="", anchor="w")
    output = scrolledtext.ScrolledText(root, wrap="word", height=22)

    def run():
        cfg = {"path": path_var.get(), "path_b": pathb_var.get(),
               "builtin": builtin_var.get() or None,
               "profile": profile_var.get() or None,
               "seed": seed_var.get(), "out": out_var.get() or None}
        try:
            code, text = run_operation(op_var.get(), cfg)
        except Exception as exc:  # a GUI must report, never traceback
            code, text = 2, f"error: {exc}"
        output.delete("1.0", "end")
        output.insert("end", text)
        status.config(text=f"exit code: {code} "
                           f"({'clean' if code == 0 else 'findings' if code == 1 else 'error'})")

    tk.Button(root, text="Run", command=run, height=2).pack(fill="x", padx=10, pady=8)
    status.pack(fill="x", padx=10)
    output.pack(fill="both", expand=True, padx=10, pady=(2, 10))
    root.mainloop()
    return 0


def main() -> int:
    return launch()


if __name__ == "__main__":
    raise SystemExit(main())
