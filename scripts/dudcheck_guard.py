#!/usr/bin/env python3
"""DudCheck site health and compliance guard (HT-16). Tier 1: plain script, stdlib only.

Checks the built site in the repo root and fails (exit 1) on:
  amazon_prices   a price next to an Amazon link, or a price stored on an Amazon catalog/bio row
  affiliate_rel   an affiliate or sponsored link whose rel is not "sponsored nofollow noopener"
  sitemap         sitemap.xml that does not parse, lists missing/duplicate/foreign URLs,
                  leaves out a built page, or disagrees with robots.txt, CNAME or canonical tags
  dark_mode       a light rule placed after the dark-mode block for the same selector, or text
                  below WCAG AA contrast (4.5:1) in light or dark mode
  pii             personal mailboxes, phone numbers, street addresses, secrets, private IPs or
                  home paths in published files (public CPSC recall contacts are allowed)

Usage:
  python3 scripts/dudcheck_guard.py                 # check the repo this script lives in
  python3 scripts/dudcheck_guard.py --root PATH     # check another checkout
  python3 scripts/dudcheck_guard.py --only sitemap,pii --json

Extra private terms (names, handles) to block can come from env DUDCHECK_PII_TERMS
(comma-separated) or ~/.config/aios/dudcheck_pii_terms.txt (one per line). They are never
stored in this public repo.
"""
import argparse, datetime, html, json, os, pathlib, re, sys, urllib.parse
import xml.etree.ElementTree as ET

REPO = pathlib.Path(__file__).resolve().parent.parent
SKIP_DIRS = {".git", "node_modules", "_src", "tests", "__pycache__"}
STATIC_PAGES = ("about.html", "contact.html", "privacy.html")
CHECKS = ("amazon_prices", "affiliate_rel", "sitemap", "dark_mode", "pii")


class Finding:
    def __init__(self, check, path, msg):
        self.check, self.path, self.msg = check, path, msg

    def __str__(self):
        return f"[{self.check}] {self.path}: {self.msg}"


def published_html(root):
    """Built pages that GitHub Pages serves (everything except _src, tests and dot dirs)."""
    out = []
    for p in sorted(root.rglob("*.html")):
        rel = p.relative_to(root)
        if any(part in SKIP_DIRS or part.startswith(".") for part in rel.parts[:-1]):
            continue
        out.append(p)
    return out


def rel_of(root, p):
    return p.relative_to(root).as_posix()


def load_json(p, default=None):
    try:
        return json.loads(p.read_text())
    except (OSError, ValueError):
        return default


# ---------------------------------------------------------------- shared HTML helpers
A_RE = re.compile(r"<a\b([^>]*)>(.*?)</a>", re.I | re.S)
ATTR_RE = re.compile(r'([\w:-]+)\s*=\s*("([^"]*)"|\'([^\']*)\')')
PRICE_RE = re.compile(r"\$\s?\d")
INLINE_TAGS = r"(?:b|i|em|strong|small|span|code|sup|sub|mark|abbr|u|s)"


def attrs(raw):
    return {m.group(1).lower(): html.unescape(m.group(3) if m.group(3) is not None else m.group(4))
            for m in ATTR_RE.finditer(raw)}


def strip_scripts(text):
    return re.sub(r"<(script|style)\b.*?</\1>", " ", text, flags=re.I | re.S)


def host_of(url):
    try:
        return (urllib.parse.urlparse(url).hostname or "").lower()
    except ValueError:
        return ""


def is_amazon(url):
    h = host_of(url)
    return h == "amzn.to" or h == "amazon.com" or h.endswith(".amazon.com")


# ---------------------------------------------------------------- 1. Amazon prices
RECALL_TEXT_PAGES = ("recalls/index.html",)
PRICE_KEY_RE = re.compile(r"price|^was$|_low$|^low$|coupon|discount|sale_amount", re.I)


def _numeric_price_keys(row):
    return [k for k, v in row.items() if PRICE_KEY_RE.search(k) and isinstance(v, (int, float))
            and not isinstance(v, bool)]


def check_amazon_prices(root):
    out = []
    cat = load_json(root / "data" / "catalog.json", {}) or {}
    for it in cat.get("items", []):
        if it.get("source") == "amazon" or it.get("asin"):
            bad = _numeric_price_keys(it)
            if bad:
                out.append(Finding("amazon_prices", "data/catalog.json",
                                   f"Amazon row {it.get('id')} stores a price in {', '.join(bad)}"))
            for key in ("price_label", "note", "name"):
                if isinstance(it.get(key), str) and PRICE_RE.search(it[key]):
                    out.append(Finding("amazon_prices", "data/catalog.json",
                                       f"Amazon row {it.get('id')} has a dollar figure in '{key}'"))
    bio = load_json(root / "data" / "bio_deals.json", {}) or {}
    for d in bio.get("deals", []) if isinstance(bio, dict) else []:
        if d.get("source_network") == "amazon":
            bad = _numeric_price_keys(d)
            if bad:
                out.append(Finding("amazon_prices", "data/bio_deals.json",
                                   f"Amazon deal #{d.get('deal_id')} stores a price in {', '.join(bad)}"))
        if d.get("alt_source") == "amazon" and PRICE_RE.search(d.get("alt_label", "") or ""):
            out.append(Finding("amazon_prices", "data/bio_deals.json",
                               f"deal #{d.get('deal_id')} Amazon button label carries a dollar figure"))

    near_after = re.compile(r"amazon[^.!?]{0,60}?\$\s?\d", re.I)
    near_before = re.compile(r"\$\s?\d[\d,.]*[^.!?$]{0,40}?\b(?:on|at|from|via)\s+amazon\b", re.I)
    for p in published_html(root):
        rel = rel_of(root, p)
        text = strip_scripts(p.read_text(errors="ignore"))
        for m in A_RE.finditer(text):
            a, inner = attrs(m.group(1)), re.sub(r"<[^>]+>", " ", m.group(2))
            if is_amazon(a.get("href", "")) and PRICE_RE.search(html.unescape(inner)):
                out.append(Finding("amazon_prices", rel, f"Amazon link text shows a price: {inner.strip()[:80]!r}"))
        for cell in re.findall(r"<td\b[^>]*>(.*?)</td>", text, re.I | re.S):
            hrefs = [attrs(x.group(1)).get("href", "") for x in A_RE.finditer(cell)]
            if hrefs and all(is_amazon(h) for h in hrefs):
                plain = html.unescape(re.sub(r"<[^>]+>", " ", cell))
                if PRICE_RE.search(plain):
                    out.append(Finding("amazon_prices", rel, f"price in an Amazon table cell: {plain.strip()[:80]!r}"))
        # Text segments split at every non-inline tag, so a link's text stands alone.
        if rel in RECALL_TEXT_PAGES:
            continue  # quotes CPSC notices ("sold at Amazon.com ... for about $40"); links still checked above
        for seg in re.split(rf"<(?!/?{INLINE_TAGS}\b)[^>]+>", text):
            plain = html.unescape(re.sub(r"<[^>]+>", " ", seg))
            plain = re.sub(r"(?i)\bamazon\.(com|ca|co\.uk)\b", "Amazon", plain)
            hit = near_after.search(plain) or near_before.search(plain)
            if hit:
                out.append(Finding("amazon_prices", rel, f"dollar figure tied to Amazon in text: {hit.group(0)[:90]!r}"))
    return out


# ---------------------------------------------------------------- 2. affiliate rel
AFFILIATE_HOSTS = ("awin1.com", "anrdoezrs.net", "jdoqocy.com", "tkqlhce.com", "dpbolvw.net", "kqzyfj.com",
                   "emjcd.com", "sjv.io", "pxf.io", "evyy.net", "goto.walmart.com", "linksynergy.com",
                   "shareasale.com", "go.skimresources.com", "redirect.viglink.com", "howl.me")
AFFILIATE_PARAMS = ("tag", "awinaffid", "irgwc", "ascsubtag", "clickref", "affid")
REQUIRED_REL = {"sponsored", "nofollow", "noopener"}


def is_affiliate(url):
    h = host_of(url)
    if h == "amzn.to" or any(h == d or h.endswith("." + d) for d in AFFILIATE_HOSTS):
        return True
    q = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
    return any(k in q for k in AFFILIATE_PARAMS) and (is_amazon(url) or bool(h))


def check_affiliate_rel(root):
    out = []
    for p in published_html(root):
        rel_path = rel_of(root, p)
        for m in A_RE.finditer(strip_scripts(p.read_text(errors="ignore"))):
            a = attrs(m.group(1))
            href = a.get("href", "")
            tokens = set(a.get("rel", "").lower().split())
            if not href.startswith(("http://", "https://", "//")):
                continue
            if is_affiliate(href) or "sponsored" in tokens:
                missing = REQUIRED_REL - tokens
                if missing:
                    out.append(Finding("affiliate_rel", rel_path,
                                       f"{host_of(href)} link rel={a.get('rel', '')!r} is missing {' '.join(sorted(missing))}"))
    return out


# ---------------------------------------------------------------- 3. sitemap
SM_NS = "http://www.sitemaps.org/schemas/sitemap/0.9"


def site_base(root):
    site = load_json(root / "data" / "site.json", {}) or {}
    return (site.get("site_base_url") or site.get("site_url") or "https://dudcheck.com").rstrip("/")


def expected_pages(root):
    src = root / "_src"
    pages = {p.relative_to(src).as_posix() for p in src.rglob("*.html")} if src.is_dir() else set()
    pages |= {s for s in STATIC_PAGES if (root / s).is_file()}
    return pages


def check_sitemap(root, today=None):
    out, f = [], "sitemap.xml"
    today = today or datetime.date.today()
    sm = root / f
    if not sm.is_file():
        return [Finding("sitemap", f, "missing")]
    try:
        tree = ET.parse(sm)
    except ET.ParseError as e:
        return [Finding("sitemap", f, f"not valid XML: {e}")]
    rootel = tree.getroot()
    if rootel.tag != f"{{{SM_NS}}}urlset":
        out.append(Finding("sitemap", f, f"root element is {rootel.tag}, expected urlset in the sitemaps.org namespace"))
    base = site_base(root)
    seen = {}
    for u in rootel.findall(f"{{{SM_NS}}}url"):
        loc_el = u.find(f"{{{SM_NS}}}loc")
        loc = (loc_el.text or "").strip() if loc_el is not None else ""
        if not loc:
            out.append(Finding("sitemap", f, "a <url> has no <loc>"))
            continue
        if not loc.startswith(base + "/"):
            out.append(Finding("sitemap", f, f"{loc} is not under {base}/"))
            continue
        path = loc[len(base) + 1:] or "index.html"
        if path.endswith("/"):
            path += "index.html"
        if path in seen:
            out.append(Finding("sitemap", f, f"duplicate URL {loc}"))
        seen[path] = loc
        if path.startswith("_") or "/_" in path:
            out.append(Finding("sitemap", f, f"{loc} points into an unpublished folder"))
        elif not (root / path).is_file():
            out.append(Finding("sitemap", f, f"{loc} has no file in the repo (404)"))
        lm = u.find(f"{{{SM_NS}}}lastmod")
        if lm is not None:
            try:
                d = datetime.date.fromisoformat((lm.text or "").strip()[:10])
                if d > today + datetime.timedelta(days=1):
                    out.append(Finding("sitemap", f, f"{loc} lastmod {d} is in the future"))
            except ValueError:
                out.append(Finding("sitemap", f, f"{loc} lastmod {lm.text!r} is not a date"))
    for page in sorted(expected_pages(root) - set(seen)):
        out.append(Finding("sitemap", f, f"built page {page} is not listed"))
    robots = root / "robots.txt"
    if not robots.is_file() or f"Sitemap: {base}/sitemap.xml" not in robots.read_text():
        out.append(Finding("sitemap", "robots.txt", f"does not point to {base}/sitemap.xml"))
    cname = root / "CNAME"
    if cname.is_file() and cname.read_text().strip() != urllib.parse.urlparse(base).netloc:
        out.append(Finding("sitemap", "CNAME", f"host {cname.read_text().strip()!r} differs from {base}"))
    for path, loc in seen.items():
        p = root / path
        if not p.is_file():
            continue
        t = p.read_text(errors="ignore")
        if re.search(r'<meta[^>]+name="robots"[^>]+noindex', t, re.I):
            out.append(Finding("sitemap", path, "listed in the sitemap but marked noindex"))
        m = re.search(r'<link rel="canonical" href="([^"]+)"', t)
        want = base + "/" + ("" if path == "index.html" else path)
        if m and m.group(1) != want:
            out.append(Finding("sitemap", path, f"canonical {m.group(1)} differs from sitemap URL {want}"))
    return out


# ---------------------------------------------------------------- 4. dark-mode contrast
NAMED = {"white": "#ffffff", "black": "#000000", "transparent": None, "inherit": None, "currentcolor": None}
COLOR_RE = re.compile(r"#[0-9a-fA-F]{3,8}\b|rgba?\([^)]*\)|\b(?:white|black)\b", re.I)
MIN_RATIO = 4.5


def parse_color(v):
    if not v:
        return None
    m = COLOR_RE.search(v)
    if not m:
        return None
    c = m.group(0).lower()
    c = NAMED.get(c, c)
    if c is None:
        return None
    if c.startswith("#"):
        h = c[1:]
        if len(h) in (3, 4):
            h = "".join(ch * 2 for ch in h[:3])
        return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4)) if len(h) >= 6 else None
    nums = re.findall(r"[\d.]+", c)
    if len(nums) >= 3:
        if len(nums) == 4 and float(nums[3]) < 1:
            return None  # translucent: can't judge without the layer under it
        return tuple(int(float(n)) for n in nums[:3])
    return None


def luminance(rgb):
    def ch(v):
        v /= 255
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    r, g, b = (ch(x) for x in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a, b):
    la, lb = sorted((luminance(a), luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def parse_css(css):
    """Ordered declarations: (order, media, selector, prop, value, important)."""
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    decls, order, i = [], 0, 0

    def rules(block, media):
        nonlocal order
        for sel, body in re.findall(r"([^{}]+)\{([^{}]*)\}", block):
            for d in body.split(";"):
                if ":" not in d:
                    continue
                prop, val = d.split(":", 1)
                prop, val = prop.strip().lower(), val.strip()
                imp = "!important" in val
                for s in sel.split(","):
                    s = " ".join(s.split())
                    if s:
                        decls.append((order, media, s, prop, val.replace("!important", "").strip(), imp))
                        order += 1

    while i < len(css):
        m = re.compile(r"@media([^{]*)\{").search(css, i)
        if not m:
            rules(css[i:], None)
            break
        rules(css[i:m.start()], None)
        depth, j = 1, m.end()
        while j < len(css) and depth:
            depth += {"{": 1, "}": -1}.get(css[j], 0)
            j += 1
        rules(css[m.end():j - 1], " ".join(m.group(1).split()))
        i = j
    return decls


def _applies(media, mode):
    if media is None:
        return True
    if "prefers-color-scheme" in media:
        return ("dark" in media) == (mode == "dark")
    return False  # print/width media: not part of the colour check


def _resolve(decls, mode, selector, props):
    best = None
    for o, media, s, prop, val, imp in decls:
        if s == selector and prop in props and _applies(media, mode):
            if best is None or (imp, o) >= (best[2], best[0]):
                best = (o, val, imp)
    return best[1] if best else None


def _bg_of(decls, mode, selector):
    v = _resolve(decls, mode, selector, ("background", "background-color"))
    return parse_color(v) if v else None


def css_contrast_findings(css, label):
    out = []
    decls = parse_css(css)
    # a) a light rule written after the dark block for the same selector + property wins in dark mode.
    for o, media, s, prop, val, imp in decls:
        if media and "prefers-color-scheme" in media and "dark" in media and prop in (
                "background", "background-color", "color", "border-color"):
            for o2, m2, s2, p2, v2, imp2 in decls:
                if o2 > o and m2 is None and s2 == s and (p2 == prop or {p2, prop} <= {"background", "background-color"}) \
                        and (imp2 or not imp):
                    out.append(Finding("dark_mode", label,
                                       f"'{s}{{{p2}:{v2}}}' comes after the dark-mode block and overrides it"))
    # b) contrast for every selector that sets a text colour or a background.
    selectors = sorted({s for _, _, s, p, _, _ in decls
                        if p in ("color", "background", "background-color") and ":" not in s
                        and not s.startswith("@")})
    for mode in ("light", "dark"):
        body_bg = _bg_of(decls, mode, "body") or ((255, 255, 255) if mode == "light" else None)
        body_fg = parse_color(_resolve(decls, mode, "body", ("color",))) or (0, 0, 0)
        if body_bg is None:
            continue
        for s in selectors:
            fg = parse_color(_resolve(decls, mode, s, ("color",)))
            bg = _bg_of(decls, mode, s)
            if bg is None:  # inherit the nearest ancestor/base selector with a background
                parts = s.split(" ")
                for anc in ([" ".join(parts[:-1])] if len(parts) > 1 else []) + [parts[-1]]:
                    while anc:
                        bg = _bg_of(decls, mode, anc)
                        if bg or "." not in anc.lstrip("."):
                            break
                        anc = anc[:anc.rfind(".")]
                    if bg:
                        break
                bg = bg or body_bg
            if fg is None:
                if s == "body" or _bg_of(decls, mode, s) is None:
                    continue  # nothing new on this selector
                fg = body_fg
            r = contrast(fg, bg)
            if r < MIN_RATIO:
                out.append(Finding("dark_mode", label,
                                   f"{mode} mode: '{s}' text {fg} on {bg} is {r:.2f}:1 (needs {MIN_RATIO}:1)"))
    return out


def check_dark_mode(root):
    out, seen = [], {}
    sources = []
    build = root / "tools" / "build.py"
    if build.is_file():
        m = re.search(r'^CSS = """(.*?)"""', build.read_text(), re.S | re.M)
        if m:
            sources.append(("tools/build.py CSS", m.group(1)))
    for p in published_html(root):
        for css in re.findall(r"<style[^>]*>(.*?)</style>", p.read_text(errors="ignore"), re.S | re.I):
            sources.append((rel_of(root, p), css))
    for label, css in sources:
        key = css.strip()
        if key in seen:
            seen[key][1] += 1
            continue
        seen[key] = [label, 1]
    for css, (label, n) in seen.items():
        extra = f" (+{n - 1} more pages with the same CSS)" if n > 1 else ""
        for f in css_contrast_findings(css, label):
            f.path += extra
            out.append(f)
    return out


# ---------------------------------------------------------------- 5. PII
EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@([A-Za-z0-9.-]+\.[A-Za-z]{2,})\b")
PHONE_RE = re.compile(r"(?<![\w/.=-])(?:\+?1[ .-])?\(?\b[2-9]\d{2}\)?[ .-]\d{3}[ .-]\d{4}\b(?![\w/-])")
ADDRESS_RE = re.compile(r"\b\d{1,5}\s+(?:[A-Z][a-z]+\s){1,3}(?:Street|St|Avenue|Ave|Road|Rd|Boulevard|Blvd|Lane|Ln|Drive|Dr|Court|Ct|Way|Place|Pl)\b\.?"
                        r"(?:,?\s+(?:Apt|Unit|Suite)\s*\w+)?,\s*[A-Z][A-Za-z .]+,?\s+[A-Z]{2}\s+\d{5}\b")  # street, city, ST 12345
SECRET_RES = (
    re.compile(r"AKIA[0-9A-Z]{16}"), re.compile(r"\bsk_(?:live|test)_[0-9A-Za-z]{16,}"),
    re.compile(r"\bgh[pousr]_[0-9A-Za-z]{30,}"), re.compile(r"github_pat_[0-9A-Za-z_]{40,}"),
    re.compile(r"\bxox[abpr]-[0-9A-Za-z-]{10,}"), re.compile(r"\bAIza[0-9A-Za-z_-]{35}"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"), re.compile(r"\bgsk_[0-9A-Za-z]{40,}"),
    re.compile(r"\bsk-(?:proj-|ant-)?[0-9A-Za-z_-]{32,}"),
)
PRIVATE_RE = re.compile(r"\b(?:127\.0\.0\.1|localhost:\d+|192\.168\.\d{1,3}\.\d{1,3}|10\.\d{1,3}\.\d{1,3}\.\d{1,3}|172\.(?:1[6-9]|2\d|3[01])\.\d{1,3}\.\d{1,3})\b|/home/[a-z_][\w-]*/|[A-Z]:\\Users\\")
PERSONAL_MAIL = ("gmail.com", "googlemail.com", "outlook.com", "hotmail.com", "live.com", "yahoo.com", "icloud.com",
                 "me.com", "proton.me", "protonmail.com", "aol.com", "gmx.com", "muse.ai", "163.com", "qq.com")
SITE_MAIL = ("dudcheck.com",)
RECALL_FILES = ("data/recalls.json", "data/recall_replacements.json", "recalls/index.html")
PII_EXT = {".html", ".json", ".xml", ".txt", ".js", ".mjs", ".md", ".yml", ".yaml", ".csv", ".css", ".py"}
PII_SELF = {"scripts/dudcheck_guard.py"}


def private_terms():
    terms = [t.strip() for t in os.environ.get("DUDCHECK_PII_TERMS", "").split(",") if t.strip()]
    f = pathlib.Path.home() / ".config" / "aios" / "dudcheck_pii_terms.txt"
    if f.is_file():
        terms += [l.strip() for l in f.read_text().splitlines() if l.strip() and not l.startswith("#")]
    return terms


def pii_files(root):
    for p in sorted(root.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(root)
        if any(part in {".git", "node_modules", "__pycache__", "tests"} for part in rel.parts):
            continue
        if rel.as_posix() in PII_SELF or (p.suffix.lower() not in PII_EXT and p.name not in ("CNAME",)):
            continue
        yield p


def check_pii(root):
    out, terms = [], [t.lower() for t in private_terms()]
    for p in pii_files(root):
        rel = rel_of(root, p)
        try:
            text = p.read_text(errors="ignore")
        except OSError:
            continue
        recall = rel in RECALL_FILES  # public CPSC recall contacts (firms' own recall desks)
        for m in EMAIL_RE.finditer(text):
            dom = m.group(1).lower()
            if dom.endswith(SITE_MAIL) or dom in ("example.com", "users.noreply.github.com") \
                    or re.search(r"\.(png|jpe?g|webp|gif|svg)$", dom):
                continue
            if recall:
                continue
            kind = "personal mailbox" if dom in PERSONAL_MAIL else "email address"
            out.append(Finding("pii", rel, f"{kind}: {m.group(0)}"))
        if not recall:
            for m in PHONE_RE.finditer(re.sub(r"<(script|style)\b.*?</\1>|https?://\S+", " ", text, flags=re.S)):
                out.append(Finding("pii", rel, f"phone number: {m.group(0)}"))
            for m in ADDRESS_RE.finditer(text):
                out.append(Finding("pii", rel, f"street address: {m.group(0)}"))
        for rx in SECRET_RES:
            for m in rx.finditer(text):
                out.append(Finding("pii", rel, f"secret-looking token: {m.group(0)[:8]}..."))
        for m in PRIVATE_RE.finditer(text):
            out.append(Finding("pii", rel, f"private host or home path: {m.group(0)}"))
        low = text.lower()
        for t in terms:
            if t in low:
                out.append(Finding("pii", rel, "contains a private term from DUDCHECK_PII_TERMS"))
    return out


# ---------------------------------------------------------------- runner
RUNNERS = {"amazon_prices": check_amazon_prices, "affiliate_rel": check_affiliate_rel,
           "sitemap": check_sitemap, "dark_mode": check_dark_mode, "pii": check_pii}


def run(root, only=CHECKS):
    return {name: RUNNERS[name](root) for name in only}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--root", default=str(REPO))
    ap.add_argument("--only", default=",".join(CHECKS), help="comma list of: " + ", ".join(CHECKS))
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    only = [c.strip() for c in a.only.split(",") if c.strip()]
    bad = [c for c in only if c not in RUNNERS]
    if bad:
        ap.error(f"unknown check(s): {', '.join(bad)}")
    res = run(pathlib.Path(a.root).resolve(), only)
    total = sum(len(v) for v in res.values())
    if a.json:
        print(json.dumps({k: [str(f) for f in v] for k, v in res.items()} | {"failures": total}, indent=2))
    else:
        for name in only:
            fs = res[name]
            print(f"{'PASS' if not fs else 'FAIL'} {name} ({len(fs)})")
            for f in fs[:50]:
                print("   ", f)
            if len(fs) > 50:
                print(f"    ... {len(fs) - 50} more")
        print(f"{'OK' if not total else 'FAILED'}: {total} problem(s)")
    return 1 if total else 0


if __name__ == "__main__":
    sys.exit(main())
