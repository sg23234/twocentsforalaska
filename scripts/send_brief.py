"""Send a daily brief (briefs/YYYY-MM-DD.md, written by write_brief.py) through Buttondown.

Run by .github/workflows/send-brief.yml when a new brief is pushed.

Who gets it is set by the BRIEF_MODE repository variable:
  review (default)  Creates a Buttondown *draft* and test-sends it only to the
                    address(es) in the BRIEF_TO secret (comma-separated). Nothing
                    goes to subscribers. To publish one, open the draft in
                    Buttondown and press Send.
  send              Sends straight to every Buttondown subscriber. Only switch to
                    this once you're happy publishing without reading first.

Needs the BUTTONDOWN_API_KEY secret. Without it, this prints a notice and exits
cleanly, so the rest of the pipeline is unaffected.

Usage: python3 scripts/send_brief.py briefs/2026-12-11.md [more files]
"""
import json
import os
import re
import sys
import urllib.error
import urllib.request
from datetime import date
from pathlib import Path

API = "https://api.buttondown.com/v1"
SITE_URL = "https://twocentsforalaska.org"
FOOTER = ("---\n\n*Drafted by Claude, an AI model, from the figures on "
          f"[Two Cents for Alaska]({SITE_URL}/). Every number in it was checked against the site's data.*")


def read_brief(path):
    text = Path(path).read_text(encoding="utf-8")
    m = re.match(r"<!--\s*(\{.*?\})\s*-->\s*\n", text)
    if not m:
        raise ValueError(f"{path}: no header line")
    meta = json.loads(m.group(1))
    body = text[m.end():].strip()
    d = date.fromisoformat(meta["date"])
    subject = f"{meta['subject']} · {d.strftime('%b')} {d.day}"
    return subject, f"{body}\n\n{FOOTER}\n"


def call(method, path, key, payload=None, extra=None):
    headers = {"Authorization": f"Token {key}", "Content-Type": "application/json",
               "X-API-Version": "2026-04-01"}
    headers.update(extra or {})
    req = urllib.request.Request(f"{API}{path}", method=method, headers=headers,
                                 data=json.dumps(payload).encode() if payload is not None else None)
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            raw = r.read().decode()
            return json.loads(raw) if raw.strip() else {}
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"Buttondown {method} {path}: {e.code} {e.read().decode(errors='replace')[:400]}") from e


def send(path, key, mode, reviewers):
    subject, body = read_brief(path)
    if mode == "send":
        call("POST", "/emails", key, {"subject": subject, "body": body, "status": "about_to_send"},
             {"X-Buttondown-Live-Dangerously": "true"})
        print(f"{path}: sent to all subscribers ({subject})")
        return
    email = call("POST", "/emails", key, {"subject": subject, "body": body, "status": "draft"})
    if not reviewers:
        print(f"::warning::{path}: Buttondown draft created, but BRIEF_TO is not set, so no one was emailed.")
        return
    call("POST", f"/emails/{email['id']}/send-draft", key, {"recipients": reviewers})
    print(f"{path}: draft created and sent for review to {len(reviewers)} address(es) ({subject})")


def main(paths):
    key = os.environ.get("BUTTONDOWN_API_KEY", "").strip()
    if not key:
        print("::notice::No BUTTONDOWN_API_KEY secret set; the brief was saved but not emailed.")
        return
    mode = (os.environ.get("BRIEF_MODE") or "review").strip().lower()
    reviewers = [a.strip() for a in os.environ.get("BRIEF_TO", "").split(",") if a.strip()]
    failed = []
    for p in paths:
        try:
            send(p, key, mode, reviewers)
        except Exception as e:  # noqa: BLE001
            print(f"::error::{p}: {e}")
            failed.append(p)
    if failed:
        sys.exit(1)


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    main(sys.argv[1:])
