"""Point the README and docs at your GitHub repository and website (run once after creating the repo).

    python scripts/set_github_repo.py your-name/meetflow
    python scripts/set_github_repo.py your-name/meetflow --site-url https://meetflow-app.github.io/

Replaces the placeholders `your-github-username/meetflow` and `https://your-github-username.github.io/meetflow/`.
"""
from __future__ import annotations

import argparse
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FILES = [ROOT / "README.md", *sorted((ROOT / "docs").glob("*.md"))]
PLACEHOLDER_REPO = "your-github-username/meetflow"
PLACEHOLDER_SITE = "https://your-github-username.github.io/meetflow/"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("repo", help="owner/name, e.g. jane/meetflow")
    ap.add_argument("--site-url", help="only if the site is not https://<owner>.github.io/<name>/")
    a = ap.parse_args()
    # Accept owner/name or any GitHub URL (https://github.com/owner/name(.git) or git@github.com:owner/name.git)
    m = re.search(r"(?:github\.com[:/])?([\w.-]+)/([\w.-]+?)(?:\.git)?/?$", a.repo.strip())
    if not m:
        raise SystemExit("Give the repository as owner/name, e.g. jane/meetflow")
    owner, name = m.group(1), m.group(2)
    a.repo = f"{owner}/{name}"
    site = (a.site_url or f"https://{owner.lower()}.github.io/{name}/").rstrip("/") + "/"
    changed = 0
    for f in FILES:
        text = f.read_text()
        new = text.replace(PLACEHOLDER_SITE, site).replace(PLACEHOLDER_REPO, a.repo)
        if new != text:
            f.write_text(new)
            changed += 1
            print(f"updated {f.relative_to(ROOT)}")
    print(f"{changed} file(s) now point to https://github.com/{a.repo} and {site}")


if __name__ == "__main__":
    main()
