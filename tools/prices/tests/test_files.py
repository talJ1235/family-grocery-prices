import gzip
import io
import unittest
import zipfile

from pricetool import filenames, normalize as n, unpack

from .helpers import gz, sample


class FileNameTest(unittest.TestCase):
    def test_price_file(self):
        f = filenames.parse("PriceFull7290027600007-001-001-20261220-030000.gz")
        self.assertEqual(("pricefull", "7290027600007", "1", "1", "2026-12-20T03:00"),
                         (f.kind, f.chain_id, f.sub_chain, f.store_id, f.stamp))

    def test_stores_files_of_three_chains(self):
        shufersal = filenames.parse("Stores7290027600007-000-20261220-020.gz")
        victory = filenames.parse("Stores7290696200003-000-20261220060101-060101.gz")
        carrefour = filenames.parse("Stores7290055700007-000-20261220-000100.xml")
        self.assertEqual("stores", shufersal.kind)
        self.assertEqual("2026-12-20T02:00", shufersal.stamp)
        self.assertEqual("2026-12-20T06:01", victory.stamp)
        self.assertEqual("2026-12-20T00:01", carrefour.stamp)
        self.assertEqual("", carrefour.store_id)

    def test_promo_is_not_price(self):
        self.assertEqual("promo", filenames.parse("Promo7290696200003-001-097-20261220-175331.gz").kind)
        self.assertEqual("promofull",
                         filenames.parse("PromoFull7290055700007-001-002-20261220-051141.gz").kind)

    def test_unknown_names(self):
        self.assertIsNone(filenames.parse("NULLPrice7290027600007-001.gz"))
        self.assertIsNone(filenames.parse("readme.txt"))

    def test_latest_per_store(self):
        best = filenames.latest_per_store([
            "PriceFull7290055700007-001-009-20261220-051017.gz",
            "PriceFull7290055700007-001-009-20261220-133300.gz",
            "Price7290055700007-001-009-20261220-170001.gz",
            "PriceFull7290055700007-001-010-20261220-051010.gz",
        ], "pricefull")
        self.assertEqual("2026-12-20T13:33", best[("7290055700007", "9")].stamp)
        self.assertEqual(2, len(best))


class UnpackTest(unittest.TestCase):
    def test_gzip_and_plain_give_the_same_tree(self):
        raw = sample("shufersal_pricefull.xml")
        self.assertEqual(unpack.parse_xml(raw).tag, unpack.parse_xml(gz(raw)).tag)

    def test_utf16_with_bom(self):
        root = unpack.parse_xml(sample("carrefour_stores.xml"))
        self.assertEqual("קרפור", root.find("ChainName").text)

    def test_zip_with_one_file(self):
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("a.xml", sample("victory_stores.xml"))
        self.assertEqual("Root", unpack.parse_xml(buffer.getvalue()).tag)

    def test_zip_with_two_files_is_refused(self):
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr("a.xml", "<a/>")
            archive.writestr("b.xml", "<b/>")
        with self.assertRaises(unpack.UnsafeFileError):
            unpack.parse_xml(buffer.getvalue())

    def test_gzip_bomb_is_stopped(self):
        bomb = gzip.compress(b"<a>" + b" " * (20 * 1024 * 1024) + b"</a>")
        self.assertLess(len(bomb), 100_000)
        with self.assertRaises(unpack.UnsafeFileError):
            unpack.decompress(bomb)

    def test_size_limit(self):
        with self.assertRaises(unpack.UnsafeFileError):
            unpack.decompress(gzip.compress(b"x" * 5000), max_bytes=1000)

    def test_doctype_and_entities_are_refused(self):
        evil = b'<?xml version="1.0"?><!DOCTYPE a [<!ENTITY x "xx">]><a>&x;</a>'
        with self.assertRaises(unpack.UnsafeFileError):
            unpack.parse_xml(evil)

    def test_broken_xml(self):
        with self.assertRaises(unpack.UnsafeFileError):
            unpack.parse_xml(b"<Root><Items>")

    def test_windows_1255(self):
        root = unpack.parse_xml("<a>חלב</a>".encode("cp1255"))
        self.assertEqual("חלב", root.text)


class NormalizeTest(unittest.TestCase):
    def test_agorot(self):
        self.assertEqual(1690, n.agorot("16.90"))
        self.assertEqual(150, n.agorot("1.5"))
        self.assertEqual(4200, n.agorot("42"))
        for bad in ["", "0", "0.00", "-3", "abc", "NaN", "99999999"]:
            self.assertIsNone(n.agorot(bad), bad)

    def test_barcode_key(self):
        self.assertEqual("7290017105383", n.barcode_key("7290017105383"))
        self.assertEqual("10900302814", n.barcode_key("010900302814"))
        self.assertEqual("", n.barcode_key("142"))          # internal code
        self.assertEqual("", n.barcode_key("72900A"))
        self.assertEqual("", n.barcode_key(None))

    def test_units_and_quantity(self):
        self.assertEqual("g", n.unit("גרם"))
        self.assertEqual("kg", n.unit('ק"ג'))
        self.assertEqual("ml", n.unit("מיליליטר"))
        self.assertEqual("l", n.unit("ליטר"))
        self.assertEqual("unit", n.unit("יחידה"))
        self.assertEqual("", n.unit("לא ידוע"))
        self.assertEqual("600", n.quantity("600.00"))
        self.assertEqual("1.5", n.quantity("1.50"))
        self.assertEqual("", n.quantity("0"))

    def test_text_values(self):
        self.assertEqual("זנלכל", n.manufacturer('זנלכל בע"מ'))
        self.assertEqual("", n.manufacturer("לא ידוע"))
        self.assertEqual("2026-03-10T12:50", n.timestamp("2026-03-10T12:50:24.000"))
        self.assertEqual("2026-12-20T09:05", n.timestamp("2026-12-20 9:05"))
        self.assertEqual("", n.timestamp("yesterday"))


if __name__ == "__main__":
    unittest.main()
