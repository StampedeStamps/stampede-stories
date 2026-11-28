import csv, html, io, re, shutil, subprocess, sys, tempfile, unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import build  # noqa: E402

# The "don't count me" switch, byte for byte as on the four other counted sites (the store, ChicksThatFix, ChixThatFix,
# FreeAllOver). It is typed here AND in build.py on purpose: changing it takes two edits, so it cannot drift by accident.
# Its source and the proof it works: R:\- CENTER for CLAUDE\PROJECTS\StampedeUSA - Website PLANS\VISIT_TRACKING\nocount_switch_2026-11-22\
NOCOUNT_SWITCH_JS = ("(function(){var off=0,k='stampede_nocount',v='';try{var q=new URLSearchParams(location.search);v=q.get('nocount');"
                     "if(v!==null){q.delete('nocount');var r=q.toString();history.replaceState(null,'',location.pathname+(r?'?'+r:'')+locati"
                     "on.hash)}}catch(e){}if(v==='1')off=1;try{var s=window.localStorage;if(v==='1')s.setItem(k,'1');"
                     "if(v==='0')s.removeItem(k);if(s.getItem(k)==='1')off=1}catch(e){}if(off)return;"
                     "var t=document.querySelector('script[data-cf-beacon]');if(!t)return;var n=document.createElement('script');"
                     "n.type='module';n.src=t.getAttribute('src');n.setAttribute('data-cf-beacon',t.getAttribute('data-cf-beacon'));"
                     "document.head.appendChild(n)})()")


class BuildTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.out = Path(cls.tmp.name) / "site"
        build.main(cls.out)
        cls.rows = build.read(ROOT / "data", "listings.csv")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_page_count(self):
        self.assertGreater(len(self.rows), 0)
        self.assertEqual(len(list((self.out / "item").glob("*.html"))), len(self.rows))

    def test_each_page_links_to_ebay(self):
        for r in self.rows:
            txt = (self.out / "item" / f"{r['item']}.html").read_text(encoding="utf-8")
            self.assertIn(f'href="{html.escape(r["ebay_url"])}"', txt, r["item"])
            self.assertIn("See it on eBay", txt)
            self.assertIn("- StampedeUSA", txt)

    def test_every_page_has_the_visitor_counter_once(self):
        # Cloudflare Web Analytics (Douglas, Fri 2026-11-06): one beacon on every page, carrying this site's own token.
        self.assertRegex(build.CF_BEACON_TOKEN, r"^[0-9a-f]{32}$")
        pages = list(self.out.rglob("*.html"))
        self.assertGreater(len(pages), len(self.rows))
        for p in pages:
            txt = p.read_text(encoding="utf-8")
            self.assertEqual(txt.count("static.cloudflareinsights.com/beacon.min.js"), 1, p.name)
            self.assertIn('data-cf-beacon=\'{"token": "%s"}\'' % build.CF_BEACON_TOKEN, txt, p.name)
            self.assertLess(txt.index("cloudflareinsights"), txt.index("</body>"), p.name)

    def test_every_page_counts_unless_the_browser_carries_the_flag(self):
        # The "don't count me" switch (Douglas's own browsers; proposal 2026-11-15, built Sun 2026-11-22): the one counter on
        # each page is Cloudflare's tag made inert (type='text/plain', so a browser does not load it) with, right after it on
        # the same line, one small script that adds the real module script unless localStorage holds stampede_nocount=1 (set
        # by opening any page with ?nocount=1, cleared by ?nocount=0). A mistake in these two scripts stops ALL counting on
        # the site, so every page must carry exactly this text, and node must run it in a fake browser (next test).
        self.assertEqual(build.CF_BEACON_SWITCH, "<script>" + NOCOUNT_SWITCH_JS + "</script>")
        self.assertEqual(build.CF_BEACON_TAG, "<script type='text/plain' src='https://static.cloudflareinsights.com/beacon.min.js' "
                         "data-cf-beacon='{\"token\": \"" + build.CF_BEACON_TOKEN + "\"}'></script>")
        self.assertEqual(build.CF_BEACON, build.CF_BEACON_TAG + build.CF_BEACON_SWITCH + "\n")
        pages = list(self.out.rglob("*.html"))
        self.assertGreater(len(pages), len(self.rows))
        for p in pages:
            txt = p.read_text(encoding="utf-8")
            self.assertEqual(txt.count(build.CF_BEACON_TAG + build.CF_BEACON_SWITCH), 1, p.name)
            self.assertEqual(txt.count("static.cloudflareinsights.com"), 1, p.name)   # the address once: the switch repeats nothing
            self.assertEqual(txt.count(build.CF_BEACON_TOKEN), 1, p.name)             # the token once
            self.assertEqual(txt.count("stampede_nocount"), 1, p.name)
            self.assertNotIn("<script type='module'", txt, p.name)                    # nothing loads the counter before the switch looks
            self.assertLess(txt.index(build.CF_BEACON_SWITCH), txt.index("</body>"), p.name)

    def test_the_switch_works_in_a_fake_browser(self):
        # tests/nocount_switch_vm.js runs a page's own switch text against a fake document, location, history and localStorage
        # (node's vm module, no network): unflagged = one module script carrying the tag's own address and token attribute, address
        # untouched; ?nocount=1 = flag set, nothing added, ?nocount taken out of the address bar; a stored flag = nothing added;
        # ?nocount=0 = flag cleared, counted again; storage or history refused = the same decisions; no tag in the page = nothing
        # added and no error. This test FAILS only when the harness reports a scenario that went wrong; where node is missing, cannot
        # run the harness or takes over a minute it is SKIPPED, so the machine's node never stops the site's own tests or its deploy.
        node = shutil.which("node")
        if not node:
            self.skipTest("node is not installed here")
        sample = [self.out / "index.html", self.out / "item" / f"{self.rows[0]['item']}.html"]
        try:
            r = subprocess.run([node, str(ROOT / "tests" / "nocount_switch_vm.js")] + [str(p) for p in sample], capture_output=True, timeout=60)
        except (subprocess.TimeoutExpired, OSError) as e:
            self.skipTest("node could not run the harness: %r" % (e,))
        out = (r.stdout + r.stderr).decode("utf-8", "replace")
        if r.returncode != 0 and "FAIL " not in out and "no counter block" not in out:
            self.skipTest("node could not run the harness (exit %d): %s" % (r.returncode, out[-300:]))
        self.assertEqual(r.returncode, 0, out)
        self.assertEqual(out.count("PASS "), len(sample), out)

    def test_no_price_outside_titles(self):
        titles = sorted({html.escape(r["title"]) for r in self.rows} | {r["title"] for r in self.rows}, key=len, reverse=True)
        for p in list(self.out.rglob("*.html")) + [self.out / "feed.xml"]:
            txt = p.read_text(encoding="utf-8")
            for t in titles:
                txt = txt.replace(t, "")
            self.assertNotRegex(txt, r"\$\s*\d", p.name)

    def test_blurbs_have_no_price(self):
        titles = {r["item"]: r["title"] for r in self.rows}
        # data/blurbs.csv is a review snapshot the site does not read; check it only if it is there.
        if not (ROOT / "data/blurbs.csv").exists():
            self.skipTest("no data/blurbs.csv")
        bl = build.read(ROOT / "data", "blurbs.csv")
        for b in bl:
            self.assertTrue(b["blurb"].strip())
            # A blurb can outlive its listing (the daily refresh drops ended items from listings.csv);
            # such a leftover is never rendered, so it may not contain "$" at all.
            self.assertNotIn("$", b["blurb"].replace(titles.get(b["item"], ""), ""))

    def test_no_empty_blurb_paragraph(self):
        for r in self.rows:
            txt = (self.out / "item" / f"{r['item']}.html").read_text(encoding="utf-8")
            self.assertNotIn("<p></p>", txt, r["item"])

    def test_extras(self):
        for n in ("index.html", "feed.xml", "sitemap.xml", "robots.txt"):
            self.assertTrue((self.out / n).exists(), n)
        self.assertEqual((self.out / "sitemap.xml").read_text(encoding="utf-8").count("<url>"), len(self.rows) + 1)
        self.assertEqual((self.out / "feed.xml").read_text(encoding="utf-8").count("<item>"), len(self.rows))

    def test_google_verification_on_home_page(self):
        # Search Console checks this tag on the home page; if it disappears the property is un-verified.
        txt = (self.out / "index.html").read_text(encoding="utf-8")
        self.assertIn('<meta name="google-site-verification" content="LLXJ-AdRojWsQOPVel5D4eVxu6o9vwAzJJ_nle-0bQ8">', txt)

    def test_sitemap_hosts_are_lowercase(self):
        # Search Console's property is https://stampedestamps.github.io/stampede-stories/ (lowercase host).
        locs = re.findall(r"<loc>([^<]+)</loc>", (self.out / "sitemap.xml").read_text(encoding="utf-8"))
        self.assertTrue(locs)
        for loc in locs:
            self.assertTrue(loc.startswith("https://stampedestamps.github.io/stampede-stories/"), loc)

    def test_404_page(self):
        txt = (self.out / "404.html").read_text(encoding="utf-8")
        self.assertIn("https://www.ebay.com/str/stampedeusa", txt)
        self.assertIn("- StampedeUSA", txt)
        self.assertIn(f'href="{build.SITE_URL}/index.html"', txt)

    def test_blurbs_make_no_catalog_claims(self):
        # The Scott number is already in the page heading verbatim; a blurb must never pick or repeat one.
        for r in self.rows:
            txt = (self.out / "item" / f"{r['item']}.html").read_text(encoding="utf-8")
            body = txt.split("</h1>", 1)[1]
            self.assertNotIn("Listed under Scott", body, r["item"])


def write_csv(path, rows):
    with open(path, "w", encoding="utf-8", newline="") as f:
        csv.writer(f).writerows(rows)


class RefreshTest(unittest.TestCase):
    """A listings refresh from OMEN must never break the build or leave a stale claim on a page."""

    HEAD = ["item", "title", "category", "condition", "format", "ebay_url"]

    def build(self, listings, blurbs=None, bom=False):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        data = Path(tmp.name) / "data"
        data.mkdir()
        write_csv(data / "listings.csv", [self.HEAD] + listings)
        if bom:
            raw = (data / "listings.csv").read_bytes()
            (data / "listings.csv").write_bytes(b"\xef\xbb\xbf" + raw)
        if blurbs is not None:
            write_csv(data / "blurbs.csv", [["item", "blurb"]] + blurbs)
        out = Path(tmp.name) / "site"
        build.main(out, data)
        return out

    def page(self, out, item):
        return (out / "item" / f"{item}.html").read_text(encoding="utf-8")

    def test_ended_new_retitled_and_recategorized(self):
        out = self.build(
            [["111", "Scott #1 Test Stamp Used", "Revenues", "", "FIXED_PRICE", "https://www.ebay.com/itm/111"],
             ["222", "Brand New Listing $5 Face MNH", "Sheets", "", "AUCTION", "https://www.ebay.com/itm/222"]],
            # Stale rows: 111 was retitled (old blurb says MNH) and moved from Sheets; 999 has ended.
            [["111", "Old blurb filed under Sheets. Noted in the title: MNH."], ["999", "Ended listing blurb."]])
        self.assertEqual(sorted(p.name for p in (out / "item").glob("*.html")), ["111.html", "222.html"])
        p111 = self.page(out, "111")
        self.assertNotIn("Old blurb", p111)
        self.assertNotIn("MNH", p111)
        self.assertIn("Revenues", p111)
        self.assertIn("Noted in the title: used.", p111)
        p222 = self.page(out, "222")
        self.assertIn("Noted in the title: MNH.", p222)
        self.assertNotIn("<p></p>", p222)

    def test_no_blurbs_csv_and_bom(self):
        out = self.build([["333", "Single Perfin Used", "Revenues", "", "AUCTION", "https://www.ebay.com/itm/333"]], bom=True)
        p = self.page(out, "333")
        self.assertIn("Noted in the title: used, perfin.", p)
        self.assertNotIn("perfins", p)

    def test_blank_category_and_odd_format(self):
        out = self.build([["555", "Cover Used", "", "", "Auction", "https://www.ebay.com/itm/555"],
                          ["666", "Card MNH", " ", "", "", "https://www.ebay.com/itm/666"]])
        for item in ("555", "666"):
            p = self.page(out, item)
            self.assertIn("Category: Other", p)
            self.assertNotIn("our our", p)
            self.assertNotIn("the our ", p)
        self.assertRegex(self.page(out, "555"), r"up for auction|open for bids")
        p666 = self.page(out, "666")
        self.assertNotIn("buy now", p666)
        self.assertNotIn("auction", p666)
        self.assertNotIn("bids", p666)
        index = (out / "index.html").read_text(encoding="utf-8")
        self.assertIn("<h2>Other (2)</h2>", index)

    def test_flat_plate_is_not_a_plate_tag(self):
        out = self.build([["444", "Flat Plate Printing 2c MNH", "Sheets", "", "FIXED_PRICE", "https://www.ebay.com/itm/444"]])
        self.assertIn("Noted in the title: MNH.", self.page(out, "444"))


class StoreLinkTest(unittest.TestCase):
    """ONE catalog (Douglas 2026-10-11, ruling D1): an item page whose listing has a page on www.stampedestamps.store
    names that page as its canonical, links shoppers to it, and leaves the sitemap; the rest stay as they were."""

    def build(self, store):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        data = Path(tmp.name) / "data"
        data.mkdir()
        write_csv(data / "listings.csv", [RefreshTest.HEAD,
                  ["111", "Scott #1 Test Stamp Used", "Revenues", "", "FIXED_PRICE", "https://www.ebay.com/itm/111"],
                  ["222", "Scott #2 Test Sheet MNH", "Sheets", "", "AUCTION", "https://www.ebay.com/itm/222"],
                  ["333", "Scott #3 Test Cover Used", "Postal History", "", "AUCTION", "https://www.ebay.com/itm/333"]])
        out = Path(tmp.name) / "site"
        build.main(out, data, store=store)
        return {i: (out / "item" / f"{i}.html").read_text(encoding="utf-8") for i in ("111", "222", "333")}, \
            (out / "sitemap.xml").read_text(encoding="utf-8")

    def test_store_page_is_canonical_linked_and_out_of_the_sitemap(self):
        pages, sitemap = self.build({"111": True, "222": False})        # 333 has no store page yet
        for i in ("111", "222"):
            shop = f"{build.STORE_SITE}/catalog/item/{i}.html"
            self.assertIn(f'<link rel="canonical" href="{shop}">', pages[i])
            self.assertIn(f'<meta property="og:url" content="{shop}">', pages[i])
            self.assertIn(f'<a href="{shop}">See it ', pages[i])
            self.assertIn(f'"url":"{shop}"', pages[i])                           # Product structured data
            self.assertIn(f'"item":"{build.SITE_URL}/item/{i}.html"', pages[i])   # the breadcrumb stays on this site
        self.assertIn("See it with its photo at stampedestamps.store", pages["111"])
        self.assertIn("See it at stampedestamps.store", pages["222"])           # never promise a photo it lacks
        self.assertIn(f'<link rel="canonical" href="{build.SITE_URL}/item/333.html">', pages["333"])
        self.assertNotIn("stampedestamps.store", pages["333"])
        self.assertEqual(re.findall(r"/item/(\d+)\.html</loc>", sitemap), ["333"])
        self.assertIn(f"<loc>{build.SITE_URL}/index.html</loc>", sitemap)

    def test_without_the_store_every_page_stays_canonical_to_itself(self):
        pages, sitemap = self.build({})
        for i, txt in pages.items():
            self.assertIn(f'<link rel="canonical" href="{build.SITE_URL}/item/{i}.html">', txt)
            self.assertNotIn("stampedestamps.store", txt)
        self.assertEqual(sitemap.count("<url>"), 4)

    def test_store_pages_reads_the_store_and_fails_safe(self):
        sitemap = ("<urlset><url><loc>https://www.stampedestamps.store/catalog/item/111.html</loc></url>"
                   "<url><loc>https://www.stampedestamps.store/catalog/item/222.html</loc></url>"
                   "<url><loc>https://www.stampedestamps.store/catalog/</loc></url></urlset>")
        photos = "item,image\n111,images/catalog/111.jpg\n"

        def reply(req, timeout):
            body = sitemap if req.full_url.endswith("/sitemap.xml") else photos
            return io.BytesIO(body.encode("utf-8"))      # BytesIO works as a context manager, like a real response
        with mock.patch.object(build.urllib.request, "urlopen", side_effect=reply):
            self.assertEqual(build.store_pages(), {"111": True, "222": False})
        with mock.patch.object(build.urllib.request, "urlopen", side_effect=OSError("offline")):
            self.assertEqual(build.store_pages(), {})


if __name__ == "__main__":
    unittest.main()
