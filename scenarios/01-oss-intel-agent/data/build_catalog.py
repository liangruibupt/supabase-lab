"""Build data/catalog.csv from catalog_seed.txt and load it into TiDB intel.repo_catalog.

For each seed repo: resolve the canonical (post-rename) name and description via
the GitHub REST API (token from `gh auth token`, never printed), then verify the
repo by fetching its raw README (200). Repos that fail are dropped and listed.

  .venv/bin/python build_catalog.py           # build csv + load TiDB
  .venv/bin/python build_catalog.py --no-load # csv only
"""
import argparse
import csv
import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

import requests

import common
from transform import CATEGORIES

SEED = common.HERE / "catalog_seed.txt"
OUT = common.HERE / "catalog.csv"
REPORT = common.HERE / "results" / "catalog_verify.json"


def read_seed():
    rows = []
    for line in SEED.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        repo, cat = line.split()
        if cat not in CATEGORIES:
            sys.exit(f"bad category {cat} for {repo}")
        rows.append((repo.lower(), cat))
    return rows


def check(args):
    repo, cat, token = args
    s = requests.Session()
    r = s.get(f"https://api.github.com/repos/{repo}", timeout=30,
              headers={"Authorization": f"Bearer {token}", "User-Agent": common.UA,
                       "Accept": "application/vnd.github+json"})
    if r.status_code != 200:
        return {"seed": repo, "ok": False, "why": f"api {r.status_code}"}
    j = r.json()
    name = j["full_name"].lower()
    url, _ = common.fetch_readme(s, name)
    desc = " ".join((j.get("description") or "").split())[:500]
    return {"seed": repo, "repo_name": name, "category": cat, "description": desc,
            "readme_url": url, "ok": url is not None,
            "why": None if url else "no raw README (200) found",
            "archived": j.get("archived"), "stars": j.get("stargazers_count")}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-load", action="store_true")
    a = ap.parse_args()
    token = subprocess.run(["gh", "auth", "token"], capture_output=True, text=True,
                           check=True).stdout.strip()
    seed = read_seed()
    with ThreadPoolExecutor(8) as ex:
        res = list(ex.map(check, [(r, c, token) for r, c in seed]))
    good, seen = [], set()
    for x in res:
        if x["ok"] and x["repo_name"] not in seen:
            seen.add(x["repo_name"])
            good.append(x)
    good.sort(key=lambda x: (x["category"], x["repo_name"]))
    with OUT.open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["repo_name", "category", "description"])
        for x in good:
            w.writerow([x["repo_name"], x["category"], x["description"]])
    REPORT.parent.mkdir(exist_ok=True)
    REPORT.write_text(json.dumps(res, ensure_ascii=False, indent=1) + "\n")
    renamed = [(x["seed"], x["repo_name"]) for x in res if x.get("repo_name") and x["seed"] != x["repo_name"]]
    bad = [(x["seed"], x["why"]) for x in res if not x["ok"]]
    by_cat = {c: sum(1 for x in good if x["category"] == c) for c in CATEGORIES}
    print(f"seed={len(seed)} kept={len(good)} by_cat={by_cat}")
    print("renamed:", renamed)
    print("dropped:", bad)
    for must in ("pgvector/pgvector", "pingcap/tidb"):
        assert must in seen, must
    if not a.no_load:
        conn = common.tidb_connect("intel", autocommit=False)
        cur = conn.cursor()
        cur.executemany(
            "INSERT INTO repo_catalog (repo_name, category, description) VALUES (%s,%s,%s) "
            "ON DUPLICATE KEY UPDATE category=VALUES(category), description=VALUES(description)",
            [(x["repo_name"], x["category"], x["description"] or None) for x in good])
        conn.commit()
        cur.execute("SELECT COUNT(*) FROM repo_catalog")
        print("tidb repo_catalog rows:", cur.fetchone()[0])
        conn.close()


if __name__ == "__main__":
    main()
