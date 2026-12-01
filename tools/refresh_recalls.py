#!/usr/bin/env python3
"""Refresh data/recalls.json from the Tallyhaus US Product Recalls Feed (Apify) for dudcheck.com/recalls/.

Tier 1 (plain script, stdlib only). Dry run by default.
    python3 tools/refresh_recalls.py                     # dry run: shows what it would request, no network, no cost
    python3 tools/refresh_recalls.py --write             # runs the Apify actor once, saves data/recalls.json
    python3 tools/refresh_recalls.py --from-file X.json  # load an exported Apify dataset instead (no network, no cost)
    python3 tools/refresh_recalls.py --from-file X.json --write
Then: python3 tools/build.py

Token: env APIFY_TOKEN, else APIFY_TOKEN=... in ~/.config/cheapass-engine/apify.env (chmod 600). Never printed.
Actor: env APIFY_RECALLS_ACTOR, else feed.apify_actor in data/recall_replacements.json.
Cost: each --write run is one actor run (pay per recall event on Apify). Keep max_results small.
If the run fails, the old data/recalls.json is kept.
"""
import datetime, json, os, pathlib, sys, urllib.parse, urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "recalls.json"
CFG = ROOT / "data" / "recall_replacements.json"
ENV_FILE = pathlib.Path.home() / ".config" / "cheapass-engine" / "apify.env"
KEEP = ("id", "source", "agency", "recallNumber", "date", "title", "productDescription", "reason",
        "hazards", "firm", "distribution", "codeInfo", "remedies", "url", "upcs")


def token():
    if os.environ.get("APIFY_TOKEN"):
        return os.environ["APIFY_TOKEN"].strip()
    try:
        for line in ENV_FILE.read_text().splitlines():
            k, _, v = line.partition("=")
            if k.strip() == "APIFY_TOKEN" and v.strip():
                return v.strip().strip("'\"")
    except OSError:
        pass
    return ""


def slim(rec):
    out = {k: rec.get(k) for k in KEEP if rec.get(k) not in (None, "", [])}
    for k, n in (("productDescription", 500), ("reason", 500), ("codeInfo", 400), ("distribution", 300)):
        if isinstance(out.get(k), str) and len(out[k]) > n:
            out[k] = out[k][: n - 1] + "…"
    if isinstance(out.get("upcs"), list):
        out["upcs"] = out["upcs"][:5]
    for k in ("hazards", "remedies"):
        if k in out and not isinstance(out[k], list):
            out[k] = [str(out[k])]
    return out


def run_actor(actor, feed, tok):
    body = json.dumps({"sources": feed.get("sources", ["cpsc"]), "daysBack": int(feed.get("days_back", 60)),
                       "maxResults": int(feed.get("max_results", 40)), "onlyNew": False}).encode()
    url = (f"https://api.apify.com/v2/acts/{urllib.parse.quote(actor, safe='~')}/run-sync-get-dataset-items?"
           + urllib.parse.urlencode({"format": "json", "clean": "1"}))
    req = urllib.request.Request(url, data=body, method="POST", headers={
        "Content-Type": "application/json", "Authorization": f"Bearer {tok}", "User-Agent": "dudcheck-recalls/1.0"})
    with urllib.request.urlopen(req, timeout=300) as r:
        data = json.load(r)
    if not isinstance(data, list):
        raise ValueError("actor did not return a list of recalls")
    return data


def main():
    write = "--write" in sys.argv
    src = sys.argv[sys.argv.index("--from-file") + 1] if "--from-file" in sys.argv else None
    feed = json.loads(CFG.read_text()).get("feed", {})
    actor = os.environ.get("APIFY_RECALLS_ACTOR") or feed.get("apify_actor", "")
    if src:
        items = json.loads(pathlib.Path(src).read_text())
        label = f"file {pathlib.Path(src).name}"
    elif not write:
        print(f"DRY RUN: would run Apify actor {actor} with sources={feed.get('sources')} "
              f"days_back={feed.get('days_back')} max_results={feed.get('max_results')}; "
              f"token {'found' if token() else 'MISSING'}. Add --write to run it (costs Apify credit).")
        return 0
    else:
        tok = token()
        if not tok:
            print("APIFY_TOKEN missing (env or ~/.config/cheapass-engine/apify.env). Nothing changed.")
            return 1
        try:
            items = run_actor(actor, feed, tok)
        except Exception as e:  # keep the old file on any failure
            print(f"Apify run failed: {type(e).__name__}. Kept the existing recalls.json.")
            return 1
        label = f"actor {actor}"
    recs = [slim(r) for r in items if isinstance(r, dict) and r.get("title")]
    recs.sort(key=lambda r: str(r.get("date") or ""), reverse=True)
    seen, uniq = set(), []
    for r in recs:
        key = r.get("id") or r.get("recallNumber") or r.get("title")
        if key not in seen:
            seen.add(key)
            uniq.append(r)
    uniq = uniq[: int(feed.get("max_results", 40))]
    print(f"{len(uniq)} recalls from {label}; newest {uniq[0].get('date') if uniq else 'none'}.")
    if not write:
        print("DRY RUN: data/recalls.json not changed. Add --write to save.")
        return 0
    old = json.loads(OUT.read_text()) if OUT.exists() else {}
    OUT.write_text(json.dumps({
        "_readme": old.get("_readme", "Written by tools/refresh_recalls.py. Do not edit by hand."),
        "fetched_at": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "source_label": "Tallyhaus US Product Recalls Feed (CPSC data)",
        "recalls": uniq,
    }, indent=1, ensure_ascii=False) + "\n")
    print("saved data/recalls.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())
