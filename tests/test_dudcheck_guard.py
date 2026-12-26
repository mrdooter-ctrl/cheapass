"""Tests for scripts/dudcheck_guard.py (HT-16). Stdlib only: python3 -m unittest discover -s tests -p 'test_*.py'"""
import datetime, importlib.util, json, pathlib, re, subprocess, sys, tempfile, unittest

REPO = pathlib.Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("dudcheck_guard", REPO / "scripts" / "dudcheck_guard.py")
guard = importlib.util.module_from_spec(spec)
spec.loader.exec_module(guard)

GOOD_CSS = """body{background:#fff;color:#111}
.bio-card{border:1px solid #ddd;background:#fff}
.cta{background:#111;color:#fff !important}
@media (prefers-color-scheme: dark){body{background:#111;color:#eee}.bio-card{background:#181818}.cta{background:#f0c14b;color:#111 !important}}"""
# The bug HT-09 fixed: the dark block sits before the light .bio-card rule, so cards stay white in dark mode.
BUGGY_CSS = """body{background:#fff;color:#111}
@media (prefers-color-scheme: dark){body{background:#111;color:#eee}.bio-card{border-color:#333;background:#181818}}
.bio-card{border:1px solid #ddd;background:#fff}"""

AMZ = "https://www.amazon.com/dp/B0TEST1234?tag=cheapass00-20"


def page(body, css=GOOD_CSS, canon="https://dudcheck.com/deals/x.html"):
    return (f'<!doctype html><html><head><link rel="canonical" href="{canon}"><style>\n{css}\n</style></head>'
            f'<body><nav><a href="../index.html">DudCheck</a></nav>{body}<hr><p><small>footer</small></p></body></html>')


GOOD_ROW = (f'<table><tr><td><a href="{AMZ}" rel="sponsored nofollow noopener" target="_blank">Anker hub</a></td>'
            f'<td><a class="cta" href="{AMZ}" rel="sponsored nofollow noopener" target="_blank">Check Amazon price &amp; coupons</a></td>'
            '<td>Budget pick for laptops.</td></tr>'
            '<tr><td><a href="https://www.gmktec.com/products/g3" rel="nofollow">GMKtec G3</a></td><td>$139.99 <span class="was">$179.99</span></td></tr></table>')


class Site:
    """A tiny valid DudCheck checkout in a temp dir; tests break one thing at a time."""

    def __init__(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self.tmp.name)
        self.write("data/site.json", json.dumps({"site_base_url": "https://dudcheck.com"}))
        self.write("data/catalog.json", json.dumps({"_amazon": {"tag": "cheapass00-20"}, "items": [
            {"id": "anker", "source": "amazon", "asin": "B0TEST1234", "price": None, "was": None},
            {"id": "g3", "source": "shopify", "price": 139.99, "was": 179.99}]}))
        self.write("data/bio_deals.json", json.dumps({"deals": [
            {"deal_id": "001", "source_network": "woot", "woot_price": 99.99, "alt_source": "amazon",
             "alt_label": "Compare on Amazon"}]}))
        self.write("_src/index.html", "<!-- {} -->\n")
        self.write("_src/deals/x.html", "<!-- {} -->\n")
        self.write("index.html", page("<h1>Home</h1>", canon="https://dudcheck.com/"))
        self.write("deals/x.html", page(GOOD_ROW))
        self.write("about.html", page("<p>Write to deals@dudcheck.com.</p>", canon="https://dudcheck.com/about.html"))
        self.sitemap(["", "deals/x.html", "about.html"])
        self.write("robots.txt", "User-agent: *\nAllow: /\nSitemap: https://dudcheck.com/sitemap.xml\n")
        self.write("CNAME", "dudcheck.com\n")

    def write(self, rel, text):
        p = self.root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)

    def sitemap(self, paths, lastmod="2026-12-03"):
        urls = "".join(f"<url><loc>https://dudcheck.com/{p}</loc><lastmod>{lastmod}</lastmod></url>" for p in paths)
        self.write("sitemap.xml", '<?xml version="1.0" encoding="UTF-8"?>\n'
                   f'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{urls}</urlset>\n')

    def check(self, name):
        fn = guard.RUNNERS[name]
        if name == "sitemap":
            return fn(self.root, today=datetime.date(2026, 12, 3))
        return fn(self.root)


class GuardTests(unittest.TestCase):
    def setUp(self):
        self.s = Site()
        self.addCleanup(self.s.tmp.cleanup)

    def assertClean(self, name):
        self.assertEqual([str(f) for f in self.s.check(name)], [])

    def assertFlags(self, name, needle):
        fs = [str(f) for f in self.s.check(name)]
        self.assertTrue(any(needle in f for f in fs), f"expected {needle!r} in {fs}")

    # --- baseline
    def test_clean_site_passes_every_check(self):
        for name in guard.CHECKS:
            with self.subTest(check=name):
                self.assertClean(name)

    # --- 1. Amazon prices
    def test_price_in_amazon_link_text(self):
        self.s.write("deals/x.html", page(f'<p><a href="{AMZ}" rel="sponsored nofollow noopener">Anker hub $19.99</a></p>'))
        self.assertFlags("amazon_prices", "Amazon link text shows a price")

    def test_price_in_amazon_table_cell(self):
        self.s.write("deals/x.html", page(f'<table><tr><td><a href="{AMZ}" rel="sponsored nofollow noopener">Anker</a> now $24</td></tr></table>'))
        self.assertFlags("amazon_prices", "price in an Amazon table cell")

    def test_dollar_figure_tied_to_amazon_in_copy(self):
        for text in ("Every pick here usually sells for under $30 on Amazon.",
                     "Amazon all-time low: $18.99 with the coupon.",
                     "It hit $12 at Amazon.com today."):
            with self.subTest(text=text):
                self.s.write("deals/x.html", page(f"<p>{text}</p>"))
                self.assertFlags("amazon_prices", "dollar figure tied to Amazon")

    def test_brand_store_prices_and_titles_are_fine(self):
        self.s.write("deals/x.html", page("<h1>Best USB-C hubs under $30</h1><p>Check Amazon for today's price.</p>" + GOOD_ROW))
        self.assertClean("amazon_prices")

    def test_amazon_catalog_row_with_price(self):
        cat = json.loads((self.s.root / "data/catalog.json").read_text())
        cat["items"][0]["price"] = 21.99
        self.s.write("data/catalog.json", json.dumps(cat))
        self.assertFlags("amazon_prices", "Amazon row anker stores a price")

    def test_amazon_bio_deal_with_price_and_priced_button(self):
        self.s.write("data/bio_deals.json", json.dumps({"deals": [
            {"deal_id": "002", "source_network": "amazon", "effective_price": 49.0},
            {"deal_id": "003", "source_network": "woot", "alt_source": "amazon", "alt_label": "Amazon $59"}]}))
        self.assertFlags("amazon_prices", "Amazon deal #002 stores a price")
        self.assertFlags("amazon_prices", "deal #003 Amazon button label")

    def test_recall_page_may_quote_cpsc_sale_prices(self):
        self.s.write("recalls/index.html", page("<p>Sold at Amazon.com from May 2026 for about $40.</p>"))
        self.assertClean("amazon_prices")

    # --- 2. affiliate rel
    def test_affiliate_link_missing_noopener(self):
        self.s.write("deals/x.html", page(f'<a href="{AMZ}" rel="sponsored nofollow">Anker</a>'))
        self.assertFlags("affiliate_rel", "missing noopener")

    def test_awin_and_cj_links_need_full_rel(self):
        for href in ("https://www.awin1.com/cread.php?awinmid=1&amp;awinaffid=2&amp;ued=https%3A%2F%2Fx.com",
                     "https://www.anrdoezrs.net/click-1-2?url=https%3A%2F%2Fx.com", "https://amzn.to/3abc"):
            with self.subTest(href=href):
                self.s.write("deals/x.html", page(f'<a href="{href}" rel="nofollow">Deal</a>'))
                self.assertFlags("affiliate_rel", "missing noopener sponsored")

    def test_any_sponsored_link_needs_full_rel(self):
        self.s.write("deals/x.html", page('<a href="https://electronics.woot.com/offers/x" rel="sponsored">Woot</a>'))
        self.assertFlags("affiliate_rel", "missing nofollow noopener")

    def test_plain_outbound_links_are_not_affiliate(self):
        self.s.write("deals/x.html", page('<a href="https://www.cpsc.gov/Recalls" rel="nofollow noopener">CPSC</a>'
                                          '<a href="https://www.gmktec.com/" rel="nofollow">GMKtec</a>'))
        self.assertClean("affiliate_rel")

    # --- 3. sitemap
    def test_sitemap_bad_xml(self):
        self.s.write("sitemap.xml", "<urlset><url><loc>broken")
        self.assertFlags("sitemap", "not valid XML")

    def test_sitemap_404_duplicate_foreign_and_missing_page(self):
        self.s.sitemap(["", "deals/x.html", "deals/x.html", "deals/gone.html"])
        self.s.write("sitemap.xml", (self.s.root / "sitemap.xml").read_text().replace(
            "</urlset>", "<url><loc>https://example.com/a.html</loc></url></urlset>"))
        self.assertFlags("sitemap", "duplicate URL")
        self.assertFlags("sitemap", "deals/gone.html has no file")
        self.assertFlags("sitemap", "is not under https://dudcheck.com/")
        self.assertFlags("sitemap", "built page about.html is not listed")

    def test_sitemap_future_lastmod_robots_cname_canonical(self):
        self.s.sitemap(["", "deals/x.html", "about.html"], lastmod="2027-06-01")
        self.s.write("robots.txt", "User-agent: *\nAllow: /\n")
        self.s.write("CNAME", "cheapass.example\n")
        self.s.write("deals/x.html", page(GOOD_ROW, canon="https://dudcheck.com/deals/y.html"))
        self.assertFlags("sitemap", "in the future")
        self.assertFlags("sitemap", "robots.txt")
        self.assertFlags("sitemap", "CNAME")
        self.assertFlags("sitemap", "canonical")

    def test_sitemap_lists_noindex_page(self):
        self.s.write("deals/x.html", page(GOOD_ROW).replace("<head>", '<head><meta name="robots" content="noindex">'))
        self.assertFlags("sitemap", "marked noindex")

    # --- 4. dark mode
    def test_light_rule_after_dark_block_is_caught(self):
        self.s.write("deals/x.html", page(GOOD_ROW, css=BUGGY_CSS))
        self.assertFlags("dark_mode", "'.bio-card{background:#fff}' comes after the dark-mode block")
        self.assertFlags("dark_mode", "dark mode: '.bio-card'")

    def test_low_contrast_text_in_dark_mode(self):
        css = GOOD_CSS.replace("}}", "}.pct{color:#060}}").replace(".cta{background:#111", ".pct{color:#060}\n.cta{background:#111")
        self.s.write("deals/x.html", page(GOOD_ROW, css=css))
        self.assertFlags("dark_mode", "'.pct' text")

    def test_descendant_inherits_card_background(self):
        css = GOOD_CSS + "\n.bio-badge{color:#060}\n@media (prefers-color-scheme: dark){.bio-card .bio-badge{color:#6fd36f}}"
        self.s.write("deals/x.html", page(GOOD_ROW, css=css))
        fs = [str(f) for f in self.s.check("dark_mode")]
        self.assertTrue(any("'.bio-badge'" in f and "dark mode" in f for f in fs), fs)
        self.assertFalse(any("'.bio-card .bio-badge'" in f for f in fs), fs)

    def test_build_py_css_is_checked_before_a_rebuild(self):
        self.s.write("tools/build.py", f'CSS = """{BUGGY_CSS}"""\n')
        self.assertFlags("dark_mode", "tools/build.py CSS")

    def test_contrast_math(self):
        self.assertAlmostEqual(guard.contrast((255, 255, 255), (0, 0, 0)), 21.0, places=1)
        self.assertEqual(guard.parse_color("#fff"), (255, 255, 255))
        self.assertEqual(guard.parse_color("rgb(17, 17, 17)"), (17, 17, 17))
        self.assertIsNone(guard.parse_color("rgba(0,0,0,.18)"))

    # --- 5. PII
    def test_personal_mailbox_phone_address_secret_private_host(self):
        self.s.write("deals/x.html", page(
            "<p>Mail me at someone.private@gmail.com or call (201) 555-0147.</p>"
            "<p>Ship to 42 Maple Street, Springfield, NJ 07081.</p>"
            "<p>key ghp_" + "a" * 36 + "</p><p>Dashboard at http://192.168.1.20:8080/</p>"))
        for needle in ("personal mailbox", "phone number", "street address", "secret-looking token", "private host"):
            with self.subTest(needle=needle):
                self.assertFlags("pii", needle)

    def test_recall_contacts_and_site_mail_are_allowed(self):
        self.s.write("data/recalls.json", json.dumps({"items": [{"contact": "recall@firm.com or 800-555-0199"}]}))
        self.assertClean("pii")

    def test_product_names_are_not_addresses(self):
        self.s.write("deals/x.html", page("<p>SanDisk 64GB USB 3.2 Flash Drive, 2 Flash Drive pack.</p>"))
        self.assertClean("pii")

    def test_private_terms_come_from_env_only(self):
        self.s.write("deals/x.html", page("<p>Built by Zorblax Q.</p>"))
        old = guard.os.environ.get("DUDCHECK_PII_TERMS")
        guard.os.environ["DUDCHECK_PII_TERMS"] = "zorblax"
        try:
            self.assertFlags("pii", "private term")
        finally:
            if old is None:
                del guard.os.environ["DUDCHECK_PII_TERMS"]
            else:
                guard.os.environ["DUDCHECK_PII_TERMS"] = old

    # --- CLI
    def test_cli_exit_codes(self):
        cmd = [sys.executable, str(REPO / "scripts" / "dudcheck_guard.py"), "--root", str(self.s.root), "--only", "affiliate_rel"]
        self.assertEqual(subprocess.run(cmd, capture_output=True).returncode, 0)
        self.s.write("deals/x.html", page(f'<a href="{AMZ}" rel="nofollow">Anker</a>'))
        r = subprocess.run(cmd + ["--json"], capture_output=True, text=True)
        self.assertEqual(r.returncode, 1)
        self.assertEqual(json.loads(r.stdout)["failures"], 1)


class LiveRepoTest(unittest.TestCase):
    def test_this_repo_passes(self):
        res = guard.run(REPO)
        problems = [str(f) for fs in res.values() for f in fs]
        self.assertEqual(problems, [], "\n".join(problems[:20]))


if __name__ == "__main__":
    unittest.main()
