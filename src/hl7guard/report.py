"""Self-contained HTML reports for validate and diff results.

One file, inline styles, no external assets, so a report can be
attached to a ticket or a CI artifact and opened anywhere. Message
data is HTML-escaped throughout: a report about untrusted captures
must never become a way to inject markup into a browser.
"""
from __future__ import annotations

import html

_STYLE = """
body { font-family: system-ui, sans-serif; margin: 2rem; color: #122; }
h1 { font-size: 1.4rem; } table { border-collapse: collapse; width: 100%; }
th, td { border: 1px solid #ccd; padding: 6px 9px; text-align: left;
         vertical-align: top; font-size: .92rem; }
th { background: #eef3fb; } .error { color: #b00020; font-weight: 600; }
.warning { color: #9a6a00; } .ok { color: #0a7a4a; font-weight: 600; }
code { font-family: ui-monospace, Consolas, monospace; }
"""


def _page(title: str, body: str) -> str:
    return ("<!DOCTYPE html>\n<html lang=\"en\"><head><meta charset=\"utf-8\">"
            f"<title>{html.escape(title)}</title><style>{_STYLE}</style>"
            f"</head><body>{body}</body></html>\n")


def validate_html(report: list[dict], total: int, bad: int) -> str:
    rows = []
    for entry in report:
        findings = entry["findings"]
        if not findings:
            rows.append(
                f"<tr><td>{html.escape(entry['file'])}</td>"
                f"<td>{html.escape(entry['control_id'] or '?')}</td>"
                f"<td>{html.escape(entry['type'])}</td>"
                f"<td class=\"ok\">clean</td></tr>")
        for finding in findings:
            sev = "error" if finding.startswith("[error]") else "warning"
            rows.append(
                f"<tr><td>{html.escape(entry['file'])}</td>"
                f"<td>{html.escape(entry['control_id'] or '?')}</td>"
                f"<td>{html.escape(entry['type'])}</td>"
                f"<td class=\"{sev}\">{html.escape(finding)}</td></tr>")
    body = (f"<h1>HL7Guard validate report</h1>"
            f"<p>{total} message(s), {bad} with errors.</p>"
            "<table><tr><th>File</th><th>Control ID</th><th>Type</th>"
            f"<th>Findings</th></tr>{''.join(rows)}</table>")
    return _page("HL7Guard validate report", body)


def diff_html(result: dict[str, list[str]]) -> str:
    rows = []
    total = 0
    for key, lines in result.items():
        for line in lines:
            total += 1
            rows.append(f"<tr><td><code>{html.escape(key)}</code></td>"
                        f"<td>{html.escape(line)}</td></tr>")
    if not rows:
        rows.append("<tr><td colspan=\"2\" class=\"ok\">no differences</td></tr>")
    body = (f"<h1>HL7Guard capture diff</h1><p>{total} difference(s).</p>"
            "<table><tr><th>Message (MSH-10)</th><th>Difference</th></tr>"
            f"{''.join(rows)}</table>")
    return _page("HL7Guard capture diff", body)
