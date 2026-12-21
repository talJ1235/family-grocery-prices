"""Reads Stores, PriceFull and PromoFull XML. Element names are matched without regard to case
because chains differ (SubChainID vs SubChainId, ZIPCode vs ZipCode, <Root> vs <Chain>)."""

from dataclasses import dataclass, field

from . import normalize as n
from .cities import city_name


def _tag(element):
    tag = element.tag
    if "}" in tag:
        tag = tag.rsplit("}", 1)[1]
    return tag.lower()


def _fields(element):
    """Direct children as {lowercase tag: text}."""
    return {_tag(child): (child.text or "") for child in element}


def _find_text(root, name):
    for element in root.iter():
        if _tag(element) == name:
            return element.text or ""
    return ""


@dataclass
class Store:
    chain_id: str
    sub_chain: str
    store_id: str
    name: str
    address: str
    city: str
    store_type: str


@dataclass
class StoresFile:
    chain_id: str
    chain_name: str
    stores: list = field(default_factory=list)


def parse_stores(root):
    chain_id = n.text(_find_text(root, "chainid"))
    chain_name = n.text(_find_text(root, "chainname"))
    result = StoresFile(chain_id, chain_name)
    for sub in root.iter():
        if _tag(sub) != "subchain":
            continue
        sub_id = n.text(_fields(sub).get("subchainid", ""))
        for element in sub.iter():
            if _tag(element) != "store":
                continue
            values = _fields(element)
            store_id = n.text(values.get("storeid", ""))
            if not store_id.isdigit():
                continue
            raw_city = n.meaningful(values.get("city", ""))
            result.stores.append(Store(
                chain_id=chain_id,
                sub_chain=str(int(sub_id)) if sub_id.isdigit() else sub_id,
                store_id=str(int(store_id)),
                name=n.text(values.get("storename", "")),
                address=n.meaningful(values.get("address", "")),
                city=city_name(raw_city),
                store_type=n.text(values.get("storetype", "")),
            ))
    return result


@dataclass
class PriceItem:
    barcode: str
    name: str
    manufacturer: str
    quantity: str
    unit: str
    unit_of_measure: str
    weighted: bool
    price: int              # agorot
    unit_price: object      # agorot or None
    updated: str            # "2026-03-10T12:50" or ""


@dataclass
class PriceFile:
    chain_id: str
    sub_chain: str
    store_id: str
    items: list = field(default_factory=list)
    skipped: int = 0


def parse_prices(root):
    header = _fields(root)
    result = PriceFile(
        chain_id=n.text(header.get("chainid", "")),
        sub_chain=n.text(header.get("subchainid", "")).lstrip("0") or "0",
        store_id=n.text(header.get("storeid", "")).lstrip("0") or "0",
    )
    for element in root.iter():
        if _tag(element) not in ("item", "product"):
            continue
        values = _fields(element)
        if "itemcode" not in values:
            continue
        # ItemType 0 = the chain's internal code (not a barcode). Status 0 = removed item.
        if n.text(values.get("itemtype", "1")) == "0" or n.text(values.get("itemstatus", "")) == "0":
            result.skipped += 1
            continue
        barcode = n.barcode_key(values.get("itemcode"))
        price = n.agorot(values.get("itemprice"))
        name = n.text(values.get("itemname")) or n.text(values.get("manufactureitemdescription"))
        if not barcode or price is None or not name:
            result.skipped += 1
            continue
        result.items.append(PriceItem(
            barcode=barcode,
            name=name,
            manufacturer=n.manufacturer(values.get("manufacturename") or values.get("manufacturername")),
            quantity=n.quantity(values.get("quantity")),
            unit=n.unit(values.get("unitqty")),
            unit_of_measure=n.meaningful(values.get("unitofmeasure")),
            weighted=n.text(values.get("bisweighted")) == "1",
            price=price,
            unit_price=n.agorot(values.get("unitofmeasureprice")),
            updated=n.timestamp(values.get("priceupdatetime") or values.get("priceupdatedate")),
        ))
    return result


@dataclass(frozen=True)
class Promo:
    price: int          # agorot, the promotion price for min_qty units together
    min_qty: str        # "1", "2", "1.5"
    ends: str           # "2027-01-02T23:59"
    description: str


def parse_promos(root, now):
    """Barcode -> the simplest promotion for everybody that is valid at `now` ("YYYY-MM-DDTHH:MM").

    Only promotions we can state honestly are kept: open to all customers (no club, no credit
    card), not a coupon or gift, with a positive promotion price. When several apply, the lowest
    price per unit wins."""
    best = {}
    for promotion in root.iter():
        if _tag(promotion) != "promotion":
            continue
        values = _fields(promotion)
        club = n.text(values.get("clubid", "0"))
        if club and not club.startswith("0"):
            continue
        if n.text(values.get("additionaliscoupon")) == "1":
            continue
        starts = n.timestamp(values.get("promotionstartdatetime") or values.get("promotionstartdate"))
        ends = n.timestamp(values.get("promotionenddatetime") or values.get("promotionenddate"))
        if not ends or (starts and starts > now) or ends < now:
            continue
        description = n.text(values.get("promotiondescription"))
        for item in promotion.iter():
            if _tag(item) not in ("promotionitem", "item"):
                continue
            item_values = _fields(item)
            if "itemcode" not in item_values:
                continue
            barcode = n.barcode_key(item_values.get("itemcode"))
            price = n.agorot(item_values.get("discountedprice"))
            if not barcode or price is None:
                continue
            min_qty = n.quantity(item_values.get("minqty")) or "1"
            # Some chains publish the price of one unit, others the price of the whole bundle;
            # the files do not say which. Keep only single-unit promotions until we know better.
            if min_qty != "1":
                continue
            promo = Promo(price, min_qty, ends, description[:80])
            current = best.get(barcode)
            if current is None or promo.price < current.price:
                best[barcode] = promo
    return best
