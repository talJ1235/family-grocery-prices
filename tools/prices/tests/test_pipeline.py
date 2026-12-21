import email.message
import gzip
import io
import json
import os
import tempfile
import unittest
import urllib.error

from pricetool import net, pipeline, sources

from .helpers import FakeFetcher, gz, sample

PROMO = """<Root><ChainID>7290055700007</ChainID><StoreID>002</StoreID><Promotions><Promotion>
  <ClubID>0</ClubID><PromotionDescription>תירס במבצע</PromotionDescription>
  <PromotionStartDateTime>2020-01-01T00:00:00</PromotionStartDateTime>
  <PromotionEndDateTime>2099-01-01T00:00:00</PromotionEndDateTime>
  <PromotionItems><Item><ItemCode>7290018359556</ItemCode><MinQty>1</MinQty>
  <DiscountedPrice>7.90</DiscountedPrice></Item>
  <Item><ItemCode>7290017105383</ItemCode><MinQty>1</MinQty>
  <DiscountedPrice>99.00</DiscountedPrice></Item></PromotionItems>
</Promotion></Promotions></Root>""".encode("utf-8")

BASE = "https://prices.carrefour.co.il/"
INDEX = """<script>
    const path = '20261220';
    const files = [{"name":"Stores7290055700007-000-20261220-000100.xml"},
      {"name":"PriceFull7290055700007-001-002-20261220-051000.gz"},
      {"name":"PriceFull7290055700007-001-002-20261219-051000.gz"},
      {"name":"PriceFull7290055700007-001-004-20261220-051013.gz"},
      {"name":"PromoFull7290055700007-001-002-20261220-051141.gz"},
      {"name":"PriceFull7290055700007-001-009-20261220-051017.gz"}];
</script>"""


def carrefour_pages():
    prices = sample("carrefour_pricefull.xml")
    # Branch 4: same products, the corn is 1 shekel more expensive.
    branch4 = prices.replace(b"<ItemPrice>9.10</ItemPrice>", b"<ItemPrice>10.10</ItemPrice>")
    folder = BASE + "20261220/"
    return {
        BASE: INDEX.encode("utf-8"),
        folder + "Stores7290055700007-000-20261220-000100.xml": sample("carrefour_stores.xml"),
        folder + "PriceFull7290055700007-001-002-20261220-051000.gz": gz(prices),
        folder + "PriceFull7290055700007-001-004-20261220-051013.gz": gz(branch4),
        folder + "PromoFull7290055700007-001-002-20261220-051141.gz": gz(PROMO),
        folder + "PriceFull7290055700007-001-009-20261220-051017.gz": gz(b"\x00not xml"),
    }


def read_gz(folder, relative):
    with open(os.path.join(folder, *relative.split("/")), "rb") as handle:
        return json.loads(gzip.decompress(handle.read()))


class PipelineTest(unittest.TestCase):
    def _temp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        return folder.name

    def setUp(self):
        self.out = self._temp()
        self.fetcher = FakeFetcher(carrefour_pages())
        self.index = pipeline.run([sources.Carrefour()], self.fetcher, self.out, log=lambda m: None)

    def test_index(self):
        with open(os.path.join(self.out, "index.json"), encoding="utf-8") as handle:
            index = json.load(handle)
        self.assertEqual(1, index["v"])
        chain = index["chains"][0]
        self.assertEqual(("7290055700007", "ok", "קרפור"), (chain["id"], chain["status"], chain["name"]))
        # Branch 9's file is broken: it is skipped, the others are kept.
        self.assertEqual(["2", "4"], [s["id"] for s in chain["stores"]])
        first = chain["stores"][0]
        self.assertEqual("אשקלון", first["city"])
        self.assertEqual("2026-12-20T05:10", first["fileTime"])   # the newest file, from its name
        self.assertEqual("chains/7290055700007/2.json.gz", first["file"])
        self.assertEqual(["catalog-0.json.gz"], index["catalog"]["files"])

    def test_branch_prices_and_promotions(self):
        data = read_gz(self.out, "chains/7290055700007/2.json.gz")
        self.assertEqual((1, "store", "2026-12-20T05:10"), (data["v"], data["kind"], data["fileTime"]))
        rows = {row[0]: dict(zip(data["fields"], row)) for row in data["items"]}
        corn = rows["7290018359556"]
        self.assertEqual((910, 227, 790), (corn["p"], corn["up"], corn["pp"]))
        # A "promotion" dearer than the shelf price is not shown.
        self.assertIsNone(rows["7290017105383"]["pp"])

    def test_chain_price_and_catalog(self):
        chain = read_gz(self.out, "chains/7290055700007/chain.json.gz")
        rows = {row[0]: row for row in chain["items"]}
        # Tie between 9.10 and 10.10: the lower price is used, never a rounded-up guess.
        self.assertEqual(910, rows["7290018359556"][1])
        self.assertEqual(2, rows["7290018359556"][2])
        catalog = read_gz(self.out, "catalog-0.json.gz")
        products = {row[0]: dict(zip(catalog["fields"], row)) for row in catalog["items"]}
        self.assertEqual("תירס מהשדה יכין 400", products["7290018359556"]["name"])
        self.assertEqual(("400", "g"), (products["7290018359556"]["qty"], products["7290018359556"]["unit"]))

    def test_old_file_not_downloaded(self):
        self.assertFalse(any("20261219" in url for url in self.fetcher.urls))

    def test_failed_chain_does_not_stop_the_run(self):
        out = self._temp()
        index = pipeline.run([sources.Victory(), sources.Carrefour()],
                             FakeFetcher(carrefour_pages()), out, log=lambda m: None)
        self.assertEqual(["failed", "ok"], [c["status"] for c in index["chains"]])


class _Response(io.BytesIO):
    def __init__(self, body, length=None):
        super().__init__(body)
        self.headers = email.message.Message()
        if length is not None:
            self.headers["Content-Length"] = str(length)

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()


class _Opener:
    def __init__(self, routes):
        self.routes = routes
        self.seen = []

    def open(self, request, timeout=None):
        self.seen.append((request.full_url, request.get_header("User-agent")))
        result = self.routes.get(request.full_url)
        if isinstance(result, Exception):
            raise result
        if result is None:
            raise urllib.error.HTTPError(request.full_url, 404, "not found", None, None)
        return _Response(*result) if isinstance(result, tuple) else _Response(result)


class FetcherTest(unittest.TestCase):
    def make(self, routes, **kwargs):
        self.sleeps = []
        opener = _Opener(routes)
        return net.Fetcher(delay_seconds=1.0, opener=opener, sleep=self.sleeps.append, **kwargs), opener

    def test_user_agent_and_robots_without_file(self):
        fetcher, opener = self.make({"https://a.test/x": b"data"})
        self.assertEqual(b"data", fetcher.get("https://a.test/x"))
        self.assertEqual("FamilyGrocery/0.1 price-tool", opener.seen[-1][1])
        self.assertEqual("https://a.test/robots.txt", opener.seen[0][0])

    def test_robots_disallow_is_honoured(self):
        fetcher, _ = self.make({"https://a.test/robots.txt": b"User-agent: *\nDisallow: /private",
                                "https://a.test/private/x": b"secret"})
        with self.assertRaises(net.DownloadError):
            fetcher.get("https://a.test/private/x")

    def test_size_limits(self):
        fetcher, _ = self.make({"https://a.test/big": (b"x" * 10, 10**9),
                                "https://a.test/liar": b"x" * 2000}, max_bytes=1000)
        with self.assertRaises(net.DownloadError):
            fetcher.get("https://a.test/big")
        with self.assertRaises(net.DownloadError):
            fetcher.get("https://a.test/liar")

    def test_one_request_at_a_time_with_pause(self):
        fetcher, _ = self.make({"https://a.test/1": b"1", "https://a.test/2": b"2"})
        fetcher.get("https://a.test/1")
        fetcher.get("https://a.test/2")
        self.assertTrue(self.sleeps and all(0 < s <= 1.0 for s in self.sleeps))

    def test_retries_then_gives_up(self):
        fetcher, opener = self.make({"https://a.test/down": urllib.error.URLError("timeout")})
        with self.assertRaises(net.DownloadError):
            fetcher.get("https://a.test/down")
        self.assertEqual(3, sum(1 for url, _ in opener.seen if url.endswith("/down")))

    def test_only_http(self):
        fetcher, _ = self.make({})
        with self.assertRaises(net.DownloadError):
            fetcher.get("file:///etc/passwd")


if __name__ == "__main__":
    unittest.main()
