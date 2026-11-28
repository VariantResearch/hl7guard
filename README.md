# HL7Guard

HL7v2 regression testing for CI: batch validation, consistent
de-identification, capture diff, and edge-case generation. A command-line
tool, not another message viewer. Everything runs locally and offline,
with one exception you control: send delivers messages only to the
receiver host and port you name. There is no cloud component and
no telemetry.

## Why
Interface teams already have editors. What breaks in production is a
vendor build quietly changing output, a capture that cannot be shared
because it contains patient data, and receivers that were never tested
against bad input. HL7Guard is built for those three jobs, in batch,
with exit codes a CI job can gate on.

## Quickstart
```bash
pip install -e .
hl7guard validate samples/synthetic_oru_r01.hl7 --builtin oru_r01
hl7guard anonymize samples/synthetic_oru_r01.hl7 --seed my-project --out deidentified/
hl7guard diff before.hl7 after.hl7
hl7guard generate samples/synthetic_oru_r01.hl7 --builtin oru_r01 --out edge/
hl7guard census samples/
hl7guard gui
```
Every command above, and every other HL7Guard feature, is included
for everyone: HL7Guard is open source under the Apache License 2.0
and no license key is required (see Licensing). The GUI offers the
same full operation list.
Exit codes: 0 clean, 1 findings or differences found, 2 file/usage
error.
Input with no HL7 message in it (an empty file, a folder with no
message files, text that is not HL7) is an exit 2 error, never a
clean pass: a CI gate pointed at the wrong file goes red, not green.

## Commands
- validate: check every message in a file or folder against a JSON profile
  (required segments/fields, allowed code lists) or a built-in profile.
  Built-in profiles cover ADT^A01 (admit), ADT^A02 (transfer), ADT^A03
  (discharge), ADT^A08 (patient update), ORM^O01 (orders), and ORU^R01
  (results), each with its event-specific required fields: a transfer
  must carry an assigned location (PV1-3), a discharge a discharge
  date/time (PV1-45), and an order an order control, a placer order
  number, and a universal service ID (ORC-1, ORC-2, OBR-4). Profiles
  match on message code and trigger event, and a message whose type
  has no section in the selected profile is reported as not
  validated, never silently passed. Validation checks the segments,
  fields, and allowed values a profile declares; it is a profile
  check, not full HL7 conformance validation.
- anonymize: replace identifiers with seeded fakes. The same patient maps
  to the same fake patient in every message, so multi-message flow still
  tests correctly. Consistency is by identifier, not spelling: the same
  MRN with or without assigning-authority components, a DOB written as a
  date or a datetime, and a phone number with different punctuation all
  map to one fake. Coverage includes the patient fields on PID
  (identifiers including the legacy PID-2 and alternate PID-4, name,
  alias, mother maiden name, DOB, address, phones, account, SSN, driver
  license, mother identifier), the PV1 visit number, insured fields on
  IN1, next-of-kin fields on NK1, and guarantor fields on GT1. A
  de-identification aid, not a HIPAA certification: free-text fields can
  contain identifiers, review output before sharing. Anonymized output
  never overwrites the input file, and replacing an existing output
  file takes --force.
- diff: field-by-field comparison of two messages or two captures, matched
  by MSH-10 control ID. A message with a control ID is only ever matched
  with the same ID on the other side (duplicates pair in order, and each
  message is matched at most once); unmatched messages are reported as
  present on one side and absent on the other, never paired positionally
  with an unrelated message. Messages with no control ID fall back to
  position.
- generate: labelled edge-case messages from a known-good one (missing
  segment, emptied required field, bad code, bad datatype, unknown type).
- census: what is actually in a capture: message counts by type, segment
  inventory, sender/receiver summary, MSH-7 time window, and per-field
  fill rates. The interface document the traffic supports, not the spec
  a sender claims.
- draft-profile: a starter validation profile drafted from a real
  capture: per message type, the segments every message carries, the
  fields that are reliably populated, and value lists pinned only for
  repeating code-like fields. Loads directly with --profile.
- watch: watch mode for live interface work. Polls a folder and
  validates each new or changed file as it lands, printing findings
  with timestamps; unchanged files are not re-reported.
- viewer: a viewer/editor window in the desktop GUI showing each
  message as labelled segments and fields, for verification and
  minor edits. In the standard release zip the viewer/editor is
  left out and a zip built with the viewer is also provided; the
  viewer module is present in the source tree, so a direct
  install from source includes it.
- verify: a second pass over a de-identified capture, flagging values
  that still look like real identifiers (identifier fields anonymize
  should have rewritten, SSN and phone shapes anywhere), with masked
  previews only.
- send / listen: live MLLP testing. send delivers a file's messages to
  a receiver and reports the ACK code per message; listen runs a
  minimal capturing receiver that stores arrivals to a file and
  answers AA. Plain sockets, no TLS (MLLP normally runs inside a VPN
  or tunnel).
- HTML reports: validate --html FILE and diff --html FILE write a
  self-contained HTML report (inline styles, escaped data) for tickets
  and CI artifacts.
- gui: a desktop window over the main file operations (validate,
  anonymize, diff, generate, census, verify, draft-profile)
  (Tkinter, standard library only), launched with hl7guard gui
  or hl7guard-gui. Watch mode and MLLP send/listen are command
  line only.

## Licensing
HL7Guard is open source under the Apache License 2.0. Every
feature is included for everyone, and no license key is
required: batch/folder mode, diff, custom profiles, JSON and
HTML reports, the edge-case generator, the capture census,
profile drafting, watch mode, the verify pass, MLLP send and
listen, the desktop GUI, and the viewer/editor. The full
license text is in LICENSE, and docs/LICENSING.md summarizes
the model, including the note on license keys from before
the open source pivot. `hl7guard license` prints the
open source status.
Support: hl7guard-support@variantresearchgroup.com.

## Packaging
Packaging is done locally (see docs/PACKAGING.md): the version is
single-sourced from the package, and
`python scripts/build_release.py` builds a versioned Windows
source zip with a SHA-256 sidecar in dist/. Installing from the
GitHub source tree is the standard path; HL7Guard is not on
PyPI yet.

## Status
v1.0.0, the first production release. It adds a desktop GUI, the
capture census, the residual-identifier verify pass, MLLP send and
listen for live interface testing, and HTML reports, and it hardens
parsing for real captures (a UTF-8 BOM no longer hides the first
message; MLLP-framed captures parse like plain ones). See
CHANGELOG.md for the full history back to 0.1.0.
Samples in this repo are synthetic and labelled synthetic.
No real patient data belongs in this repo, ever.

## Get HL7Guard
The source is public on GitHub at
https://github.com/VariantResearch/hl7guard and installs
straight from the repo:

```bash
git clone https://github.com/VariantResearch/hl7guard.git
cd hl7guard
pip install .
```

Or install without cloning first:

```bash
pip install git+https://github.com/VariantResearch/hl7guard.git
```

HL7Guard is free and open source under the Apache License 2.0.
There are no paid tiers and no license keys.
