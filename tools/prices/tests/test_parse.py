import unittest

from pricetool import parse, sources, unpack
from pricetool.catalog import CatalogBuilder
from pricetool.parse import PriceItem

from .helpers import sample


def root(name):
    return unpack.parse_xml(sample(name))


class StoresTest(unittest.TestCase):
    def test_shufersal_chain_root_and_city_codes(self):
        stores = parse.parse_stores(root("shufersal_stores.xml"))
        self.assertEqual("7290027600007", stores.chain_id)
        self.assertEqual("שופרסל", stores.chain_name)
        first = stores.stores[0]
        self.assertEqual(("1", "756", "שלי באר יעקב", "באר יעקב"),
                         (first.sub_chain, first.store_id, first.name, first.city))
        self.assertEqual(["באר יעקב", "הרצליה", "ראשון לציון"], [s.city for s in stores.stores])

    def test_carrefour_utf16_and_padded_ids(self):
        stores = parse.parse_stores(root("carrefour_stores.xml"))
        self.assertEqual(["2", "4", "9"], [s.store_id for s in stores.stores])
        self.assertEqual("1", stores.stores[0].sub_chain)
        self.assertEqual(["אשקלון", "אשקלון", "רעננה"], [s.city for s in stores.stores])

    def test_victory_other_casing_and_city_names(self):
        stores = parse.parse_stores(root("victory_stores.xml"))
        self.assertEqual("1", stores.stores[0].sub_chain)        # <SubChainId>
        self.assertEqual(["גן יבנה", "גדרה", "שדרות"], [s.city for s in stores.stores])
        self.assertEqual("הכישור 8", stores.stores[0].address)


class PricesTest(unittest.TestCase):
    def test_shufersal_items(self):
        prices = parse.parse_prices(root("shufersal_pricefull.xml"))
        self.assertEqual(("7290027600007", "1", "1"),
                         (prices.chain_id, prices.sub_chain, prices.store_id))
        self.assertEqual(3, len(prices.items))
        beans = prices.items[1]
        self.assertEqual("11182700954", beans.barcode)
        self.assertEqual(1290, beans.price)
        self.assertEqual(294, beans.unit_price)
        self.assertEqual(("439", "g"), (beans.quantity, beans.unit))
        self.assertEqual("2026-09-30T08:54", beans.updated)

    def test_carrefour_manufacturer_suffix_removed(self):
        prices = parse.parse_prices(root("carrefour_pricefull.xml"))
        corn = prices.items[1]
        self.assertEqual(("7290018359556", "זנלכל", 910), (corn.barcode, corn.manufacturer, corn.price))

    def test_victory_internal_codes_are_skipped(self):
        prices = parse.parse_prices(root("victory_pricefull.xml"))
        self.assertEqual(["5711953103285", "7290000318530"], [i.barcode for i in prices.items])
        self.assertEqual(2, prices.skipped)
        self.assertEqual(4200, prices.items[0].price)


class PromosTest(unittest.TestCase):
    def test_valid_general_promotion(self):
        promos = parse.parse_promos(root("victory_promofull.xml"), now="2026-12-20T12:00")
        self.assertEqual(2390, promos["7290001327791"].price)
        self.assertEqual("2027-01-02T23:59", promos["7290001327791"].ends)

    def test_promotion_not_yet_started_or_ended(self):
        self.assertEqual({}, parse.parse_promos(root("victory_promofull.xml"), now="2026-11-01T00:00"))
        self.assertEqual({}, parse.parse_promos(root("victory_promofull.xml"), now="2027-02-01T00:00"))

    def test_coupons_are_left_out(self):
        self.assertEqual({}, parse.parse_promos(root("shufersal_promofull.xml"), now="2026-12-20T12:00"))

    def test_club_and_multi_buy_left_out(self):
        xml = """<Root><Promotions>
          <Promotion><ClubID>1</ClubID><PromotionStartDateTime>2026-01-01T00:00</PromotionStartDateTime>
            <PromotionEndDateTime>2027-01-01T00:00</PromotionEndDateTime><PromotionItems><Item>
            <ItemCode>7290000000001</ItemCode><MinQty>1</MinQty><DiscountedPrice>5</DiscountedPrice>
            </Item></PromotionItems></Promotion>
          <Promotion><ClubID>0</ClubID><PromotionStartDateTime>2026-01-01T00:00</PromotionStartDateTime>
            <PromotionEndDateTime>2027-01-01T00:00</PromotionEndDateTime><PromotionItems><Item>
            <ItemCode>7290000000002</ItemCode><MinQty>2</MinQty><DiscountedPrice>10</DiscountedPrice>
            </Item></PromotionItems></Promotion>
        </Promotions></Root>""".encode()
        self.assertEqual({}, parse.parse_promos(unpack.parse_xml(xml), now="2026-12-20T12:00"))

    def test_carrefour_many_items(self):
        promos = parse.parse_promos(root("carrefour_promofull.xml"), now="2026-12-20T12:00")
        self.assertEqual(13, len(promos))
        self.assertTrue(all(p.price == 4000 for p in promos.values()))


def item(barcode, name, quantity="500", unit="g", price=1000, maker="תנובה"):
    return PriceItem(barcode, name, maker, quantity, unit, "100 גרם", False, price, None, "")


class CatalogTest(unittest.TestCase):
    def test_one_vote_per_chain_and_longer_name_on_tie(self):
        builder = CatalogBuilder()
        for _ in range(5):                      # five branches of one chain
            builder.add("A", item("7290000000001", "חלב 3%"))
        builder.add("B", item("7290000000001", "חלב טרי 3% בקרטון"))
        entries, conflicts = builder.build()
        self.assertEqual("חלב טרי 3% בקרטון", entries[0].name)
        self.assertEqual(2, entries[0].chains)
        self.assertEqual([], conflicts)

    def test_majority_inside_a_chain(self):
        builder = CatalogBuilder()
        builder.add("A", item("7290000000001", "קוטג׳ 5%"))
        builder.add("A", item("7290000000001", "קוטג׳ 5%"))
        builder.add("A", item("7290000000001", "קוטג׳ 5% טעות הקלדה ארוכה"))
        entries, _ = builder.build()
        self.assertEqual("קוטג׳ 5%", entries[0].name)

    def test_conflicts(self):
        builder = CatalogBuilder()
        builder.add("A", item("7290000000001", "שוקולד מריר", "100", "g"))
        builder.add("B", item("7290000000001", "סבון כביסה", "1", "kg"))
        builder.add("A", item("7290000000002", "פסטה", "500", "g"))
        builder.add("B", item("7290000000002", "פסטה פנה", "0.5", "kg"))   # same size
        entries, conflicts = builder.build()
        self.assertEqual(2, len(entries))
        self.assertEqual(1, len(conflicts))
        self.assertEqual("7290000000001", conflicts[0]["b"])
        self.assertIn("names", conflicts[0])
        self.assertIn("sizes", conflicts[0])


class ListingTest(unittest.TestCase):
    def test_shufersal_page(self):
        files, last = sources.parse_shufersal_page(sample("shufersal_listing.html").decode("utf-8"))
        self.assertEqual(22, last)
        self.assertEqual("PriceFull7290027600007-001-001-20261220-030000.gz", files[0][0])
        self.assertIn("&sr=b&", files[0][1])               # &amp; unescaped
        self.assertEqual(2, len(files))

    def test_carrefour_index(self):
        folder, names = sources.parse_carrefour_index(sample("carrefour_index.html").decode("utf-8"))
        self.assertEqual("20261220", folder)
        self.assertEqual(3, len(names))
        self.assertTrue(names[2].startswith("Stores"))

    def test_laibcatalog_files(self):
        names = sources.parse_laib_files(sample("laib_getfiles.json").decode("utf-8"))
        self.assertEqual(4, len(names))
        self.assertEqual([], sources.parse_laib_files("not json"))
        self.assertEqual([], sources.parse_laib_files('{"a": 1}'))

    def test_expiring_link_is_refreshed(self):
        from pricetool import filenames
        ref = sources.FileRef(filenames.parse("PriceFull7290027600007-001-001-20261220-030000.gz"),
                              "https://x.blob.core.windows.net/p/a.gz?se=2000-01-01T00%3A00%3A00Z",
                              refresh=lambda: "https://fresh")
        self.assertEqual("https://fresh", ref.current_url())
        ref.url = "https://x.blob.core.windows.net/p/a.gz?se=2999-01-01T00%3A00%3A00Z"
        self.assertTrue(ref.current_url().startswith("https://x."))


if __name__ == "__main__":
    unittest.main()
