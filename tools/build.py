#!/usr/bin/env python3
"""Build CheapAss: _src/**/*.html + data/*.json -> site pages (same paths).

Tier 1 (plain script, stdlib only). Run after refresh_prices.py.
Markers in src pages:
  {{TABLE:<group>}}  {{TABLE:<group>:pertb}}  {{TABLE:<group>:cloud}}
  {{BRAND:<Brand>}}      every product from one brand
  {{DEALS}} / {{DEALS:<Brand>}}   only real price drops, biggest % first
  {{SEASON}} {{SEASON_NOTE}}      sale heading/note from data/site.json by date
  {{CHECKED_AT}}  {{ROOT}} (relative path to site root)
  {{ROUTE:<url>|<sub_id>}}       outbound URL wrapped by scripts/affiliate_router.js (attribute-safe)
  {{RECALLS}}                     recall cards from data/recalls.json + data/recall_replacements.json
Catalog rows may set "route_url" (wrapped by affiliate_router.js, sub_id web_<group>_<id>) and
"price_label" (fixed link text for rows that never carry a price, e.g. free software).
First line of each src page: <!-- {"title": "...", "description": "..."} -->
A price shows only if checked within 14 days (store feeds) or 45 days (manual).
Links: manual link in links.json > Amazon product link (rows with "asin") > Awin deep link (brand approved) > plain store URL.
Amazon rows ("source": "amazon", "asin"): never store or show a price (Amazon rules); the link carries the
_amazon tag plus the UTM fields in _amazon.utm. Optional "faq": [[q, a], ...] in the meta line adds a
visible FAQ block and FAQPage schema.
"""
import json, re, html, datetime, pathlib, urllib.parse, sys, subprocess, os

ROOT = pathlib.Path(__file__).resolve().parent.parent
SRC = ROOT / "_src"  # underscore: GitHub Pages does not publish it
TODAY = datetime.date.fromisoformat(sys.argv[1]) if len(sys.argv) > 1 else datetime.date.today()
MAX_AGE = {"shopify": 14, "manual": 45}

CSS = """body{font-family:Georgia,serif;max-width:780px;margin:0 auto;padding:14px 16px;background:#fff;color:#111;line-height:1.5}
h1{font-size:1.55em;margin:.2em 0 .15em} h2{font-size:1.2em;margin-top:1.4em} .tag{color:#555;margin:2px 0 10px}
.brand{font-weight:bold;color:#111;text-decoration:none} nav{font-size:.9em;margin-bottom:6px;line-height:1.8} nav a{margin-right:10px}
.comm{font-size:.86em;color:#444;margin:0 0 8px} .comm a{margin-right:8px}
.note{background:#ffffcc;border:1px solid #cc9;padding:6px 8px;font-size:.86em;margin:6px 0 10px} .sale{background:#111;color:#fff;padding:7px 10px;font-weight:bold;margin:8px 0}
.complete{background:#f7f7f7;border:1px solid #ddd;padding:10px 12px;margin:14px 0;font-size:.93em}
.cta{display:inline-block;background:#111;color:#fff !important;padding:5px 10px;border-radius:4px;text-decoration:none;font-family:system-ui,-apple-system,sans-serif;font-size:.84em;font-weight:600;white-space:nowrap}
.cta:hover{background:#333}
.wrap{overflow-x:auto} table{border-collapse:collapse;width:100%;margin:10px 0;font-size:.95em}
td,th{border-bottom:1px solid #ddd;padding:7px 5px;text-align:left;vertical-align:top} th{font-size:.85em;color:#555}
.was{color:#767676;text-decoration:line-through} .pct{color:#060;font-weight:bold} a{color:#00c} small{color:#666}
label{display:block;margin:6px 0} input{font:inherit;width:7em} .out{font-size:1.1em;background:#f4f4f4;padding:8px}
.bio-controls{margin:12px 0 14px}
.bio-search{width:100%;max-width:460px;padding:9px 11px;font-size:1em;border:1px solid #bbb;border-radius:6px;box-sizing:border-box}
.bio-pills{display:flex;flex-wrap:wrap;gap:6px;margin-top:9px}
.bio-pill{background:#f3f3f3;border:1px solid #ccc;border-radius:999px;padding:5px 11px;font-size:.84em;cursor:pointer;font-family:system-ui,-apple-system,sans-serif}
.bio-pill.active{background:#111;color:#fff;border-color:#111;font-weight:600}
.bio-card{border:1px solid #ddd;border-radius:8px;padding:12px 14px;margin:12px 0;background:#fff}
.bio-card.is-target{outline:2px solid #060;box-shadow:0 0 0 3px rgba(0,102,0,.18)}
.bio-card.is-trap{border-left:4px solid #b00020}
.bio-top{display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;font-family:system-ui,-apple-system,sans-serif;font-size:.82em;margin-bottom:4px}
.bio-num{font-weight:700;background:#111;color:#fff;padding:2px 7px;border-radius:4px}
.bio-badge{font-weight:700;color:#060}
.bio-card.is-trap .bio-badge{color:#b00020}
.bio-price{margin:6px 0;font-family:system-ui,-apple-system,sans-serif;font-size:.94em}
.bio-actions{display:flex;flex-wrap:wrap;gap:8px;margin-top:8px}
.related{border-top:1px solid #ddd;margin-top:18px;padding-top:4px} .related ul{padding-left:1.2em;margin:6px 0}
/* Dark mode must stay LAST: same-specificity rules after it would override it (HT-09). */
@media (prefers-color-scheme: dark){body{background:#111;color:#eee}.brand{color:#eee}.sale{background:#eee;color:#111}.note{background:#332;border-color:#665}.complete{background:#1c1c1c;border-color:#333}.cta{background:#f0c14b;color:#111 !important}.cta:hover{background:#ffd262}td,th{border-color:#333}a{color:#8af}.tag,th,small{color:#aaa}.out{background:#222}input{background:#222;color:#eee;border:1px solid #555}.bio-card{border-color:#333;background:#181818}.bio-pill{background:#222;color:#eee;border-color:#444}.bio-pill.active{background:#f0c14b;color:#111;border-color:#f0c14b}.bio-search{background:#222;color:#eee;border-color:#555}.bio-num{background:#eee;color:#111}.related{border-color:#333}.comm{color:#bbb}.pct{color:#5cd65c}.was{color:#999}.bio-badge{color:#6fd36f}.bio-card.is-trap .bio-badge{color:#ff7a8a}}"""


def nav(r, brand="DudCheck"):
    return (f'<nav><a class="brand" href="{r}index.html">{html.escape(brand)}</a> '
            f'<a href="{r}bio/index.html">Live Bio Feed</a>'
            f'<a href="{r}deals/gmktec.html">GMKtec</a><a href="{r}deals/beelink.html">Beelink</a>'
            f'<a href="{r}deals/unifydrive.html">UnifyDrive</a>'
            f'<a href="{r}deals/blackview.html">Blackview</a>'
            f'<a href="{r}guides/cheap-nas.html">NAS guide</a><a href="{r}guides/mini-pc-homelab.html">Mini PC guide</a>'
            f'<a href="{r}guides/index.html">All guides</a><a href="{r}index.html#under-30">Under $30</a>'
            f'<a href="{r}index.html#ladders">Ladders</a><a href="{r}index.html#fixes">Fix BOMs</a></nav>')


def page_titles():
    """Short page names (meta title minus the brand suffix) keyed by site path, for internal links."""
    out = {}
    for src in SRC.rglob("*.html"):
        meta = json.loads(src.read_text().split("\n", 1)[0].strip()[4:-3])
        out[src.relative_to(SRC).as_posix()] = re.sub(r"\s*[|\u2014-]\s*DudCheck\s*$", "", meta["title"]).strip()
    return out


# Site-wide footer links to hub and tool pages that the top nav leaves out (HT-09 crawl paths).
FOOTER_MORE = (("q/index.html", "Buyer Q&amp;A"), ("recalls/index.html", "Recall checker"),
               ("woot-search/index.html", "Woot calculator"), ("print-gear/index.html", "Screen printing BOM"))


def footer_more(c, r):
    links = [f'<a href="{r}{p}">{label}</a>' for p, label in FOOTER_MORE if p in c.titles]
    return ("More from DudCheck: " + " &middot; ".join(links) + "<br>") if links else ""


def related_block(c, rel_path, r, body):
    """'Related on DudCheck' list from data/related.json (editorial internal links, no prices)."""
    items = []
    for t in (c.related.get("pages") or {}).get(rel_path) or []:
        if t == rel_path:
            continue
        if t not in c.titles:
            print(f"related.json: {rel_path} -> {t} has no source page, skipped", file=sys.stderr)
            continue
        href = r + t
        if f'href="{href}"' in body:
            continue
        items.append(f'<li><a href="{html.escape(href)}">{html.escape(c.titles[t])}</a></li>')
    if not items:
        return ""
    return '<section class="related"><h2>Related on DudCheck</h2><ul>' + "".join(items) + "</ul></section>"


def community_bar(site):
    comm = dict(site.get("community") or {})
    comm["telegram_url"] = comm.get("telegram_url") or "https://t.me/+73dFUF7jdtw0ZWIx"
    comm["discord_url"] = comm.get("discord_url") or "https://discord.gg/uQzU9YDXG5"
    links = []
    for key, label in (("telegram_url", "Telegram Deals"), ("discord_url", "Discord"), ("x_url", "X (@CheapAssHomelab)")):
        u = (comm.get(key) or "").strip()
        if u.startswith("https://"):
            links.append(f'<a href="{html.escape(u)}" rel="noopener" target="_blank">{label}</a>')
    if not links:
        return ""
    return '<p class="comm"><b>Get daily deal drops:</b> ' + " &middot; ".join(links) + "</p>"


def load(name, default=None):
    p = ROOT / "data" / name
    return json.loads(p.read_text()) if p.exists() else default


def fresh(it):
    if it.get("price") is None or not it.get("checked"):
        return False
    age = (TODAY - datetime.date.fromisoformat(it["checked"])).days
    return 0 <= age <= MAX_AGE.get(it.get("source"), 14)


def drop(it):
    return fresh(it) and it.get("was") and it["was"] > it["price"]


def pct(it):
    return round(100 * (1 - it["price"] / it["was"])) if drop(it) else 0


class Ctx:
    def __init__(self):
        cat = load("catalog.json")
        self.items, self.awin = cat["items"], cat.get("_awin", {})
        self.amazon_tag = cat.get("_amazon", {}).get("tag", "")
        self.amazon_utm = cat.get("_amazon", {}).get("utm", {})
        self.links = load("links.json", {})
        self.site = load("site.json", {})
        self.bio = load("bio_deals.json", {})
        self.recalls = load("recalls.json", {})
        self.recall_map = load("recall_replacements.json", {})
        self.related = load("related.json", {})
        self.titles = page_titles()
        self.routed = route_catalog_urls(self.items)

    def url(self, it):
        manual = self.links.get(it["id"], "")
        if manual:
            return manual, True
        if it.get("route_url"):
            r = self.routed.get(it["id"]) or {}
            if r.get("url"):
                return r["url"], r.get("network") not in RAW_NETWORKS
            return it["route_url"], False
        if it.get("asin") and self.amazon_tag:
            q = urllib.parse.urlencode({"tag": self.amazon_tag, **self.amazon_utm, **it.get("utm", {})})
            return f"https://www.amazon.com/dp/{it['asin']}?{q}", True
        base = it.get("url") or it.get("feed") or "#"
        b = self.awin.get("brands", {}).get(it.get("brand", ""), {})
        if self.awin.get("affid") and b.get("approved") and b.get("mid"):
            q = urllib.parse.urlencode({"awinmid": b["mid"], "awinaffid": self.awin["affid"], "ued": base})
            return "https://www.awin1.com/cread.php?" + q, True
        return base, False

    def link(self, it, text, cls=""):
        u, aff = self.url(it)
        rel = "sponsored nofollow noopener" if aff else "nofollow"
        extra = ' target="_blank"' if aff else ""
        c_attr = f' class="{cls}"' if cls else ""
        return f'<a{c_attr} href="{html.escape(u)}" rel="{rel}"{extra}>{html.escape(text)}</a>'


    def amazon(self, it):
        if not (self.amazon_tag and it.get("amazon")):
            return ""
        u = "https://www.amazon.com/s?" + urllib.parse.urlencode({"k": it["amazon"], "tag": self.amazon_tag})
        return f'<br><small><a href="{html.escape(u)}" rel="sponsored nofollow noopener">Check Amazon</a></small>'


def price_cell(c, it):
    if it.get("price_label"):
        return c.link(it, it["price_label"])
    if it.get("source") == "amazon":
        return c.link(it, "Check Amazon price & coupons \u2192", cls="cta")
    if not fresh(it):
        return c.link(it, "See today's price")
    s = f"<b>${it['price']:,.2f}</b>"
    if drop(it):
        s += f' <span class="was">${it["was"]:,.2f}</span>'
        if pct(it) >= 5:
            s += f' <span class="pct">-{pct(it)}%</span>'
        elif it["was"] - it["price"] >= 25:
            s += f' <span class="pct">${it["was"] - it["price"]:,.0f} off</span>'
    if it.get("cta_label") and it.get("brand") != "Blackview":
        s += "<br>" + c.link(it, it["cta_label"], cls="cta")
    return s


def table(c, rows, mode=None, show_cols=True):
    rows = [i for i in rows if i.get("available") is not False]
    if not rows:
        return "<p><small>Nothing listed right now. Check back after the next price check.</small></p>"
    if mode == "pertb":
        rows = sorted(rows, key=lambda i: (not fresh(i), (i["price"] / i["tb"]) if fresh(i) else 0))
    cols = list(rows[0].get("cols", {}).keys()) if show_cols else []
    head = ["Product", "Price"] + (["Per TB"] if mode == "pertb" else []) \
        + (["Per year, kept 5 yrs"] if mode == "cloud" else []) + cols + ["Why it's here"]
    out = ['<div class="wrap"><table>', "<tr>" + "".join(f"<th>{h}</th>" for h in head) + "</tr>"]
    for i in rows:
        plain_cta = "<br><small>" + c.link(i, i["cta_label"]) + "</small>" if i.get("brand") == "Blackview" and i.get("cta_label") else ""
        cells = [c.link(i, i["name"]) + plain_cta + c.amazon(i), price_cell(c, i)]
        if mode == "pertb":
            cells.append(f"${i['price']/i['tb']:,.2f}" if fresh(i) else "-")
        if mode == "cloud":
            cells.append("-" if not fresh(i) else
                         f"${i['price']/5:,.0f}" if i.get("kind") == "lifetime" else f"${i['price']:,.0f}")
        cells += [html.escape(i.get("cols", {}).get(k, "")) for k in cols]
        cells.append(html.escape(i.get("note", "")))
        out.append("<tr>" + "".join(f"<td>{x}</td>" for x in cells) + "</tr>")
    out.append("</table></div>")
    return "\n".join(out)


def blackview_instock(c):
    rows = [
        i for i in c.items
        if i.get("brand") == "Blackview" and i.get("available") is not False and fresh(i)
    ]
    if not rows:
        return "<li>Currently out of stock — check back soon.</li>"
    out = []
    for i in rows:
        mem = html.escape(i.get("cols", {}).get("Memory") or i.get("name", "Blackview MP20"))
        s = f"<li><b>{mem}:</b> <b>${i['price']:,.2f}</b>"
        if drop(i):
            s += f' <span class="was">${i["was"]:,.2f}</span>'
            if pct(i) >= 5:
                s += f' <span class="pct">-{pct(i)}%</span>'
        s += "</li>"
        out.append(s)
    return "\n".join(out)


def season(c):
    for s in c.site.get("seasons", []):
        if s["from"] <= TODAY.isoformat() <= s["to"]:
            return s
    return {"heading": "This week's price drops", "note": ""}


RAW_NETWORKS = ("raw", "woot_raw", "walmart_raw", "cj_raw")
ROUTE_RE = re.compile(r"\{\{ROUTE:([^|}]+)\|([\w-]+)\}\}")
GOV_HOSTS = ("cpsc.gov", "saferproducts.gov", "fda.gov", "usda.gov", "fsis.usda.gov")


def sub_id(*parts):
    return "_".join(re.sub(r"[^a-z0-9]+", "_", str(p).lower()).strip("_") or "na" for p in parts)


def router_batch(requests):
    """Wrap URLs through scripts/affiliate_router.js --batch. Returns {id: {url, network, route, sub_id}}."""
    if not requests:
        return {}
    router_js = ROOT / "scripts" / "affiliate_router.js"
    router_cfg = ROOT / "config" / "affiliate-router.json"
    proc = subprocess.run(
        ["node", str(router_js), "--batch", str(router_cfg)],
        input=json.dumps(requests),
        text=True,
        capture_output=True,
        check=True,
    )
    return {row["id"]: row for row in json.loads(proc.stdout)}


def route_catalog_urls(items):
    reqs = [{"id": it["id"], "url": it["route_url"], "sub_id": it.get("sub_id") or sub_id("web", it["group"], it["id"])}
            for it in items if it.get("route_url")]
    return router_batch(reqs)


def route_markers(body):
    """Replace {{ROUTE:url|sub_id}} with the router's URL (HTML-escaped). Returns (body, any_amazon)."""
    found = list(ROUTE_RE.finditer(body))
    if not found:
        return body, False
    reqs = [{"id": f"r{n}", "url": html.unescape(m.group(1)), "sub_id": m.group(2)} for n, m in enumerate(found)]
    routed = router_batch(reqs)
    amazon = any(r.get("network") == "amazon" for r in routed.values())
    n = iter(range(len(found)))
    return ROUTE_RE.sub(lambda m: html.escape(routed[f"r{next(n)}"]["url"]), body), amazon


def safe_gov_url(u):
    try:
        p = urllib.parse.urlparse(str(u or ""))
    except ValueError:
        return ""
    host = (p.hostname or "").lower()
    if p.scheme == "https" and any(host == h or host.endswith("." + h) for h in GOV_HOSTS):
        return str(u)
    return ""


def clip(text, n):
    t = " ".join(str(text or "").split())
    return t if len(t) <= n else t[: n - 1].rstrip() + "\u2026"


def match_recall(rec, cfg):
    text = " ".join([str(rec.get("title") or ""), str(rec.get("productDescription") or ""),
                     " ".join(rec.get("hazards") or [])]).lower()
    def hit(words):
        return any(re.search(r"\b" + re.escape(w.lower()) + r"\b", text) for w in words)
    if hit(cfg.get("no_affiliate_keywords", [])):
        return None
    for cat in cfg.get("categories", []):
        if hit(cat.get("keywords", [])):
            return cat
    return None


def render_recalls(c):
    def e(x):  # feed text is untrusted: escape HTML and build markers
        return html.escape(str(x)).replace("{", "&#123;").replace("}", "&#125;")
    data, cfg = c.recalls or {}, c.recall_map or {}
    recs = list(data.get("recalls", []))[: int(cfg.get("max_cards", 40))]
    cats = cfg.get("categories", [])
    routed = router_batch([
        {"id": cat["id"], "url": "https://www.amazon.com/s?" + urllib.parse.urlencode({"k": cat["amazon_query"]}),
         "sub_id": sub_id("web", "recalls", cat["id"])}
        for cat in cats if cat.get("amazon_query")])
    r = "{{ROOT}}"
    parts = []
    fetched = data.get("fetched_at")
    parts.append(f'<p class="tag">Recall feed last updated: <b>{e(fetched or "not yet")}</b>. '
                 f'Source: {e(data.get("source_label") or "Tallyhaus US Product Recalls Feed (CPSC data)")}.</p>')
    used = {}
    cards = []
    for rec in recs:
        cat = match_recall(rec, cfg)
        rid = e(re.sub(r"[^A-Za-z0-9_-]+", "-", str(rec.get("id") or rec.get("recallNumber") or "rc")))
        tags = (cat["id"] if cat else "other")
        if cat:
            used[cat["id"]] = cat
        official = safe_gov_url(rec.get("url"))
        hazards = "; ".join(rec.get("hazards") or []) or clip(rec.get("reason"), 240)
        remedies = "; ".join(rec.get("remedies") or [])
        rows = [f'<p style="margin:4px 0"><small><b>Hazard:</b> {e(clip(hazards, 260))}</small></p>']
        if remedies:
            rows.append(f'<p style="margin:4px 0"><small><b>What to do:</b> {e(clip(remedies, 200))}</small></p>')
        if rec.get("codeInfo"):
            rows.append(f'<p style="margin:4px 0"><small><b>Models / codes:</b> {e(clip(rec["codeInfo"], 220))}</small></p>')
        if rec.get("distribution"):
            rows.append(f'<p style="margin:4px 0"><small><b>Sold at:</b> {e(clip(rec["distribution"], 180))}</small></p>')
        actions = []
        if official:
            actions.append(f'<a class="cta" href="{e(official)}" rel="nofollow noopener" target="_blank">Read the official recall notice</a>')
        swap = ""
        if cat:
            amz = routed.get(cat["id"], {}).get("url")
            links = []
            if amz:
                links.append(f'<a class="cta" href="{html.escape(amz)}" rel="sponsored nofollow noopener">{html.escape(cat.get("cta_label", "Check Amazon for certified replacements"))} &rarr;</a>')
            if cat.get("page"):
                links.append(f'<a href="{r}{html.escape(cat["page"])}">{html.escape(cat.get("page_label", "Our picks"))}</a>')
            firm = clip(rec.get("firm"), 80)
            avoid = f' Skip {e(firm)} for this item until the recall notice says the fix is done.' if firm else ""
            swap = (f'<div class="complete" style="margin:8px 0 0"><small><b>Safer swap checklist ({html.escape(cat["label"])}):</b> '
                    f'{html.escape(cat["checklist"])}{avoid}</small><div class="bio-actions">{"".join(links)}</div></div>')
        cards.append(
            f'<article id="{rid}" class="bio-card is-trap" data-tags="{html.escape(tags)}" data-id="{rid}">'
            f'<div class="bio-top"><span><span class="bio-num">{e(str(rec.get("date") or ""))}</span> &middot; '
            f'{e(str(rec.get("agency") or "CPSC"))}'
            + (f' &middot; Recall {e(str(rec["recallNumber"]))}' if rec.get("recallNumber") else "")
            + f'</span><span class="bio-badge">{html.escape(cat["label"] if cat else "RECALL")}</span></div>'
            f'<h2 style="margin:.25em 0 .2em;font-size:1.08em">{e(clip(rec.get("title"), 160))}</h2>'
            + "".join(rows)
            + (f'<div class="bio-actions">{"".join(actions)}</div>' if actions else "")
            + swap + '</article>')
    if not cards:
        parts.append('<p class="note">The recall feed has not run yet, so there are no recalls to show. '
                     'Until it does, search the official list at <a href="https://www.cpsc.gov/Recalls" rel="nofollow noopener">cpsc.gov/Recalls</a>.</p>')
    else:
        pills = ['<button class="bio-pill active" data-filter="all">All</button>'] + [
            f'<button class="bio-pill" data-filter="{html.escape(k)}">{html.escape(v["label"])}</button>' for k, v in used.items()]
        parts.append('<div class="bio-controls"><input id="bio-search" class="bio-search" type="search" '
                     'placeholder="Search by brand, product or model number..." aria-label="Search recalls">'
                     f'<div class="bio-pills">{"".join(pills)}</div></div><div id="bio-list">')
        parts.extend(cards)
        parts.append("</div>" + FILTER_JS)
    b2b = str(cfg.get("b2b_url") or "")
    bh = (urllib.parse.urlparse(b2b).hostname or "").lower()
    if b2b.startswith("https://") and (bh == "apify.com" or bh.endswith(".apify.com")):
        parts.append('<p class="complete"><b>For sellers, QA teams and developers:</b> this list is '
                     f'<a href="{html.escape(b2b)}" rel="noopener" target="_blank">Powered by Tallyhaus Recall API on Apify</a>. '
                     'FDA, USDA and CPSC recalls in one feed, with UPCs and only-new alerts.</p>')
    return "\n".join(parts), bool(cards)


def route_bio_urls(bio_data):
    requests = []
    for d in bio_data.get("deals", []):
        if d.get("url"):
            requests.append({"id": f"main_{d['deal_id']}", "url": d["url"], "sub_id": d.get("sub_id", f"ig_bio_{d['deal_id']}")})
        if d.get("alt_url"):
            requests.append({"id": f"alt_{d['deal_id']}", "url": d["alt_url"], "sub_id": d.get("alt_sub_id", f"ig_bio_{d['deal_id']}_alt")})
    return router_batch(requests)


FILTER_JS = (
    '<script>(function(){var q=document.getElementById("bio-search"),'
        'pills=document.querySelectorAll(".bio-pill"),cards=document.querySelectorAll(".bio-card"),cur="all";'
        'function run(){var t=(q?q.value:"").trim().toLowerCase().replace(/^#/,"");'
        'cards.forEach(function(c){var tags=(c.getAttribute("data-tags")||"").split(/\\s+/),'
        'txt=c.textContent.toLowerCase(),id=(c.getAttribute("data-id")||"").toLowerCase();'
        'var okF=(cur==="all")||tags.indexOf(cur)>=0, okQ=!t||txt.indexOf(t)>=0||id===t;'
        'c.style.display=(okF&&okQ)?"":"none";});}'
        'function markHash(){var h=location.hash.replace(/^#/,"");cards.forEach(function(c){'
        'c.classList.toggle("is-target",!!h&&c.id===h);});}'
        'if(q){q.addEventListener("input",run);}'
        'pills.forEach(function(b){b.addEventListener("click",function(){pills.forEach(function(x){x.classList.remove("active");});'
        'b.classList.add("active");cur=b.getAttribute("data-filter");run();});});'
        'window.addEventListener("hashchange",markHash);markHash();})();</script>'
)


def render_bio(c):
    bio = c.bio or {}
    deals = [d for d in bio.get("deals", []) if not d.get("sold_out", False)]
    quick = bio.get("quick_hub_cards", [])
    routed = route_bio_urls(bio)
    dollar_re = re.compile(r"\$\d")

    banner = bio.get("active_promo_banner", "")
    parts = []
    if banner:
        parts.append(f'<div class="sale">{html.escape(banner)}</div>')
    parts.append(
        '<div class="bio-controls">'
        '<input id="bio-search" class="bio-search" type="search" placeholder="Search by #ID (e.g. #008) or keyword (OLED, Sennheiser, UPS)..." aria-label="Search deals">'
        '<div class="bio-pills">'
        '<button class="bio-pill active" data-filter="all">All</button>'
        '<button class="bio-pill" data-filter="woot-verified">Woot Verified</button>'
        '<button class="bio-pill" data-filter="promo-app">Promo/App Drops</button>'
        '<button class="bio-pill" data-filter="traps">Traps &amp; Better Alts</button>'
        '<button class="bio-pill" data-filter="homelab">Homelab</button>'
        '<button class="bio-pill" data-filter="under-30">Under $30</button>'
        '<button class="bio-pill" data-filter="fixes">Fixes</button>'
        '</div></div><div id="bio-list">'
    )

    for d in deals:
        did = html.escape(d["deal_id"])
        verdict = d.get("verdict", "BUY")
        is_trap = verdict.startswith("SKIP")
        tags = list(d.get("tags", []))
        if not is_trap and "promo-app" not in tags:
            tags.append("promo-app")
        tag_str = " ".join(tags)
        main_route = routed.get(f"main_{d['deal_id']}", {})
        main_href = main_route.get("url") or d.get("url", "#")
        src_net = d.get("source_network", "woot")

        # Split Compliance Wall: never emit hardcoded prices on Amazon primary cards
        if src_net == "amazon":
            if dollar_re.search(str(d.get("audit_note", ""))) or dollar_re.search(str(d.get("promo_note", ""))):
                raise ValueError(f"Split Compliance Wall violation in bio deal #{d['deal_id']}")
            price_html = '<div class="bio-price"><b>Check Amazon for today\'s price &amp; clippable coupons</b></div>'
            main_cta = "Check Amazon price &amp; coupons &rarr;"
        else:
            price_html = (
                f'<div class="bio-price"><b>${d["effective_price"]:,.2f}</b> at checkout '
                f'<span class="was">${d["woot_price"]:,.2f}</span> '
                f'<span class="pct">-{d["true_discount_pct"]:.2f}% true</span> &middot; '
                f'<small>{html.escape(d.get("promo_note", ""))}</small></div>'
            )
            main_cta = "View Woot listing &rarr;" if is_trap else "Get this Woot deal &rarr;"

        alt_btn = ""
        if d.get("alt_url"):
            alt_route = routed.get(f"alt_{d['deal_id']}", {})
            alt_href = alt_route.get("url") or d["alt_url"]
            alt_lbl = d.get("alt_label", "Check Amazon for today's price & clippable coupons")
            if d.get("alt_source") == "amazon" and dollar_re.search(alt_lbl):
                raise ValueError(f"Split Compliance Wall violation on alt_label #{d['deal_id']}")
            alt_btn = f'<a class="cta" href="{html.escape(alt_href)}" rel="sponsored nofollow noopener">{html.escape(alt_lbl)}</a>'

        card_cls = "bio-card is-trap" if is_trap else "bio-card"
        primary_cls = "" if is_trap else "cta"
        # Non-Amazon trap cards only: private-audit style price-history link (no Amazon prices involved).
        hist_link = ""
        if is_trap and src_net != "amazon" and d.get("product"):
            q = urllib.parse.quote(d.get("product", ""), safe="")
            hist_link = (f'<a href="https://pricehistory.app/?search={q}" rel="nofollow noopener" '
                         f'target="_blank">Verify price history</a>')
        parts.append(
            f'<article id="{did}" class="{card_cls}" data-tags="{html.escape(tag_str)}" data-id="{did}">'
            f'<div class="bio-top"><span><span class="bio-num">#{did}</span> &middot; {html.escape(d.get("category", ""))} &middot; {html.escape(d.get("condition", ""))}</span>'
            f'<span class="bio-badge">{html.escape(verdict)}</span></div>'
            f'<h2 style="margin:.25em 0 .2em;font-size:1.08em">{html.escape(d.get("product", ""))}</h2>'
            f'{price_html}'
            f'<p style="margin:4px 0"><small><b>4-Point Audit:</b> {html.escape(d.get("audit_note", ""))} ({html.escape(d.get("compare_note", ""))})</small></p>'
            f'<div class="bio-actions">{alt_btn}<a class="{primary_cls}" href="{html.escape(main_href)}" rel="sponsored nofollow noopener">{main_cta}</a>{hist_link}</div>'
            f'</article>'
        )

    for q in quick:
        qid = html.escape(q["deal_id"])
        tags = html.escape(" ".join(q.get("tags", [])))
        parts.append(
            f'<article id="{qid}" class="bio-card" data-tags="{tags}" data-id="{qid}">'
            f'<div class="bio-top"><span><span class="bio-num">#{qid}</span> &middot; {html.escape(q.get("category", ""))}</span>'
            f'<span class="bio-badge">{html.escape(q.get("badge", "HUB"))}</span></div>'
            f'<h2 style="margin:.25em 0 .2em;font-size:1.08em">{html.escape(q.get("title", ""))}</h2>'
            f'<p style="margin:4px 0"><small>{html.escape(q.get("summary", ""))}</small></p>'
            f'<div class="bio-actions"><a class="cta" href="{html.escape(q.get("href", "#"))}">{html.escape(q.get("cta", "Open →"))}</a></div>'
            f'</article>'
        )

    parts.append(
        '</div>' + FILTER_JS
    )
    return "\n".join(parts)


def render(c, body, r):
    used = []
    has_bio = "{{BIO_FEED}}" in body
    if has_bio:
        body = body.replace("{{BIO_FEED}}", render_bio(c))
    has_recalls = "{{RECALLS}}" in body
    if has_recalls:
        rc_html, _ = render_recalls(c)
        body = body.replace("{{RECALLS}}", rc_html)
    body, routed_amazon = route_markers(body)

    def tab(m):
        kind, arg, mode = m.group(1), m.group(2), m.group(3)
        if kind == "TABLE":
            rows = [i for i in c.items if i["group"] == arg]
        elif kind == "BRAND":
            rows = [i for i in c.items if i.get("brand") == arg]
            rows.sort(key=lambda i: (i["group"], not fresh(i), i.get("price") or 0))
        else:  # DEALS
            rows = [i for i in c.items if drop(i) and i.get("brand") and (not arg or i.get("brand") == arg)]
            rows.sort(key=lambda i: -pct(i))
        used.extend(rows)
        same = len({tuple(i.get("cols", {})) for i in rows}) == 1
        return table(c, rows, mode, show_cols=(kind != "DEALS" and same))

    body = re.sub(r"\{\{(TABLE|BRAND|DEALS)(?::([\w ]+))?(?::(\w+))?\}\}", tab, body)
    s = season(c)
    dates = [i["checked"] for i in used if fresh(i)]
    checked = max(dates) if dates else None
    body = (body.replace("{{SEASON}}", html.escape(s["heading"]))
                .replace("{{SEASON_NOTE}}", html.escape(s.get("note", "")))
                .replace("{{CHECKED_AT}}", checked or "not yet")
                .replace("{{BLACKVIEW_INSTOCK}}", blackview_instock(c))
                .replace("{{ROOT}}", r))
    return (body, bool(used) or has_bio or has_recalls or routed_amazon, checked,
            any(i.get("source") == "amazon" for i in used) or has_bio or has_recalls or routed_amazon)


def analytics_tags(site):
    cfg = site.get("analytics") or {}
    safe = re.compile(r"^[A-Za-z0-9_-]{3,40}$")
    out = []
    ga4 = (cfg.get("ga4_id") or "").strip()
    if ga4 and safe.match(ga4):
        e = html.escape(ga4)
        out.append(
            f'<script async src="https://www.googletagmanager.com/gtag/js?id={e}"></script>\n'
            f'<script>window.dataLayer=window.dataLayer||[];function gtag(){{dataLayer.push(arguments);}}'
            f'gtag("js",new Date());gtag("config","{e}");'
            f'document.addEventListener("click",function(ev){{var a=ev.target.closest&&ev.target.closest("a[href*=\\"amazon.com\\"]");'
            f'if(a){{gtag("event","amazon_outbound_click",{{link_url:a.href,page_path:location.pathname}});}}}});</script>'
        )
    clarity = (cfg.get("clarity_id") or "").strip()
    if clarity and safe.match(clarity):
        e = html.escape(clarity)
        out.append(
            f'<script>(function(c,l,a,r,i,t,y){{c[a]=c[a]||function(){{(c[a].q=c[a].q||[]).push(arguments)}};'
            f't=l.createElement(r);t.async=1;t.src="https://www.clarity.ms/tag/"+i;'
            f'y=l.getElementsByTagName(r)[0];y.parentNode.insertBefore(t,y);}})'
            f'(window,document,"clarity","script","{e}");</script>'
        )
    gc = (cfg.get("goatcounter_code") or "").strip()
    if gc and safe.match(gc):
        e = html.escape(gc)
        out.append(f'<script data-goatcounter="https://{e}.goatcounter.com/count" async src="//gc.zgo.at/count.js"></script>')
    return "\n".join(out)


def build_page(c, src):
    rel = src.relative_to(SRC)
    r = "../" * (len(rel.parts) - 1)
    meta_line, body = src.read_text().split("\n", 1)
    meta = json.loads(meta_line.strip()[4:-3])
    body, has_products, checked, has_amazon = render(c, body, r)
    faq = meta.get("faq") or []
    schema = ""
    if faq:
        body += "\n<h2>FAQ</h2>\n" + "\n".join(
            f"<h3>{html.escape(q)}</h3>\n<p>{html.escape(a)}</p>" for q, a in faq)
        ld = {"@context": "https://schema.org", "@type": "FAQPage", "mainEntity": [
            {"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": a}} for q, a in faq]}
        schema = '<script type="application/ld+json">' + json.dumps(ld).replace("</", "<\\/") + "</script>"
    base = (c.site.get("site_base_url") or c.site.get("site_url") or "https://dudcheck.com").rstrip("/")
    brand = c.site.get("brand_name") or "DudCheck"
    ebrand = html.escape(brand)
    disclosure = ""
    if has_amazon:
        disclosure = ('<p class="note"><b>Disclosure:</b> As an Amazon Associate I earn from qualifying purchases. '
                      f'{ebrand} also uses affiliate links for Woot, Walmart, Mobile Pixels, and partner retailers — '
                      'if you buy through our links, we may earn a commission at no extra cost to you. '
                      'We also earn commissions through other affiliate programs, including Awin. '
                      f'<b>Picks reviewed: {TODAY.isoformat()}.</b> '
                      'Check Amazon for today\'s price &amp; clippable coupons — prices change by the hour. '
                      '<b>Tip:</b> Look for the green clippable coupon box under the price before adding to cart.</p>')
    elif has_products:
        disclosure = ('<p class="note"><b>Disclosure:</b> Some links on this page are affiliate links for Amazon, Woot, Walmart, Mobile Pixels, Anyking, and partner retailers. '
                      f'If you buy through them, {ebrand} may earn a commission at no extra cost to you. '
                      'We also earn commissions through other affiliate programs, including Awin. '
                      f'Prices last checked: <b>{checked or "not yet"}</b> on each brand\'s own US store. '
                      'Prices change fast. Check at checkout. '
                      f'As an Amazon Associate, {ebrand} earns from qualifying purchases.</p>')
    canon = ""
    if base:
        canon_path = "" if rel.as_posix() == "index.html" else rel.as_posix()
        canon = f'<link rel="canonical" href="{base}/{canon_path}">'
    verify_parts = []  # Verification tags kept in site.json so rebuilds never drop them
    if c.site.get("google_site_verification"):
        verify_parts.append(f'<meta name="google-site-verification" content="{html.escape(c.site["google_site_verification"])}" />')
    # Impact.com media-property verification slot: set data/site.json "impact_site_verification"
    # or env IMPACT_VERIFY_META for a build. Empty value emits nothing.
    impact_meta = (c.site.get("impact_site_verification") or os.environ.get("IMPACT_VERIFY_META") or "").strip()
    if impact_meta:
        verify_parts.append(f"<meta name='impact-site-verification' value='{html.escape(impact_meta)}'>")
    verify = "\n".join(verify_parts)
    analytics = analytics_tags(c.site)
    # TEMPORARY Sovrn site-validation snippet (named pages only; placed directly before </body>; remove after validation).
    sovrn_snip = ""
    sv = c.site.get("sovrn_validation") or {}
    if sv.get("key") and rel.as_posix() in (sv.get("pages") or []) and re.match(r"^[A-Za-z0-9]{16,64}$", sv["key"]):
        sovrn_snip = (
            '<script type="text/javascript">\n'
            f"  var vglnk = {{key: '{sv['key']}'}};\n"
            "  (function(d, t) {var s = d.createElement(t);\n"
            "    s.type = 'text/javascript';s.async = true;\n"
            "    s.src = '//cdn.viglink.com/api/vglnk.js';\n"
            "    var r = d.getElementsByTagName(t)[0];\n"
            "    r.parentNode.insertBefore(s, r);\n"
            "  }(document, 'script'));\n"
            "</script>\n"
        )
    page = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<link rel="icon" href="/favicon.ico?v=a5a53bb" sizes="any">
<link rel="icon" type="image/png" href="/favicon.png?v=a5a53bb">
<link rel="apple-touch-icon" href="/apple-touch-icon.png?v=a5a53bb">
<title>{html.escape(meta['title'])}</title>
<meta name="description" content="{html.escape(meta['description'])}">
{canon}
{verify}
{analytics}
{schema}
<style>
{CSS}
</style>
</head>
<body>
{nav(r, brand)}
{community_bar(c.site)}
{disclosure}
{body}
{related_block(c, rel.as_posix(), r, body)}
<hr>
<p><small>{footer_more(c, r)}<a href="{r}about.html">About</a> &middot; <a href="{r}contact.html">Contact</a> &middot; <a href="{r}privacy.html">Privacy Policy</a><br>{ebrand} is a one-person deal &amp; hardware fix list. No sponsored rankings. If a deal dies, it comes off the page. As an Amazon Associate, {ebrand} earns from qualifying purchases. Page built {TODAY.isoformat()}.</small></p>
{sovrn_snip}</body>
</html>
"""
    out = ROOT / rel
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(page)
    print("built", rel.as_posix())


def main():
    c = Ctx()
    pages = []
    for src in sorted(SRC.rglob("*.html")):
        build_page(c, src)
        pages.append(src.relative_to(SRC).as_posix())
    for extra in ("about.html", "contact.html", "privacy.html"):
        if (ROOT / extra).is_file() and extra not in pages:
            pages.append(extra)
    base = (c.site.get("site_base_url") or c.site.get("site_url") or "https://dudcheck.com").rstrip("/")
    if base:  # CNAME + sitemap + robots so custom domain deploys & search engines work cleanly
        host = urllib.parse.urlparse(base).netloc
        if host:
            (ROOT / "CNAME").write_text(host + "\n")
        urls = "".join(
            f"<url><loc>{base}/" + ("" if p == "index.html" else p) + f"</loc><lastmod>{TODAY.isoformat()}</lastmod></url>"
            for p in pages
        )
        (ROOT / "sitemap.xml").write_text('<?xml version="1.0" encoding="UTF-8"?>\n'
            f'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{urls}</urlset>\n')
        (ROOT / "robots.txt").write_text(f"User-agent: *\nAllow: /\nSitemap: {base}/sitemap.xml\n")


if __name__ == "__main__":
    main()
