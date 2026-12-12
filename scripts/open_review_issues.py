"""Open a GitHub issue for each new edition a fetcher couldn't read (site/data/needs-review.json).

Run by refresh-publications.yml with GITHUB_TOKEN and GITHUB_REPOSITORY set. Each entry gets
one issue; its number is saved back so later runs don't open duplicates. Close the issue and
set "resolved" on the entry (or let the fetcher do it once it reads the edition) when done.
"""
import json
import os
import sys
import urllib.request
from pathlib import Path

REVIEW = Path(__file__).resolve().parent.parent / "site" / "data" / "needs-review.json"


def main():
    token, repo = os.environ.get("GITHUB_TOKEN"), os.environ.get("GITHUB_REPOSITORY")
    if not REVIEW.exists():
        return
    items = json.loads(REVIEW.read_text())
    todo = {k: v for k, v in items.items() if not v.get("resolved") and not v.get("issue")}
    if not todo:
        print("No new editions waiting for review.")
        return
    if not token or not repo:
        sys.exit("GITHUB_TOKEN / GITHUB_REPOSITORY not set; can't open issues")
    for k, v in todo.items():
        body = (f"A scheduled check found a new edition for the **{v['page']}** page but couldn't fill it in automatically.\n\n"
                f"- Source: {v['url']}\n- Why: {v['why']}\n- Flagged: {v['flagged']}\n\n"
                f"Update `site/data/manual/` by hand from the source, then close this issue and set "
                f"`\"resolved\"` on `{k}` in `site/data/needs-review.json`.")
        req = urllib.request.Request(f"https://api.github.com/repos/{repo}/issues", method="POST",
                                     data=json.dumps({"title": f"Data update needed: {v['title']}", "body": body,
                                                      "labels": ["data-update"]}).encode(),
                                     headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"})
        with urllib.request.urlopen(req, timeout=60) as r:
            v["issue"] = json.loads(r.read())["number"]
        print(f"Opened issue #{v['issue']} for {k}")
    REVIEW.write_text(json.dumps(items, indent=1, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main()
