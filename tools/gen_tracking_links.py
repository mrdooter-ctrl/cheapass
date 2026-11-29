#!/usr/bin/env python3
"""Add auditable price-history `tracking_links` to every SKU in data/catalog.json.

Links (private audit aids; no prices stored):
  camelcamelcamel: https://camelcamelcamel.com/product/{ASIN}
  keepa:           https://keepa.com/#!product/1-{ASIN}
  pricehistory:    https://pricehistory.app/?search={URL_ENCODED_URL_OR_MODEL}

Idempotent. Dry-run by default; pass --write to save.
"""
import json, pathlib, sys, urllib.parse

ROOT = pathlib.Path(__file__).resolve().parent.parent
CATALOG = ROOT / "data" / "catalog.json"


def tracking_links(item: dict) -> dict:
    links = {}
    asin = item.get("asin")
    if asin:
        links["camelcamelcamel"] = f"https://camelcamelcamel.com/product/{asin}"
        links["keepa"] = f"https://keepa.com/#!product/1-{asin}"
    q = item.get("url") or item.get("name") or ""
    if asin:
        q = f"https://www.amazon.com/dp/{asin}"
    if q:
        links["pricehistory"] = "https://pricehistory.app/?search=" + urllib.parse.quote(q, safe="")
    return links


def main():
    data = json.loads(CATALOG.read_text())
    changed = 0
    for it in data["items"]:
        new = tracking_links(it)
        if it.get("tracking_links") != new:
            it["tracking_links"] = new
            changed += 1
    with_asin = sum(1 for it in data["items"] if it.get("asin"))
    print(f"ITEMS={len(data['items'])} WITH_ASIN={with_asin} CHANGED={changed}")
    if "--write" in sys.argv:
        CATALOG.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n")
        print("CATALOG_WRITTEN")
    else:
        print("[DRY RUN] pass --write to save")


if __name__ == "__main__":
    main()
