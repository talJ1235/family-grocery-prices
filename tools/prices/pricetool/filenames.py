"""Reads the published file names, e.g. PriceFull7290027600007-001-001-20261220-030000.gz.

The regulation fixes the parts (chain code, sub-chain, store, time stamp) but not the exact
spelling, so Stores files differ per chain:
  Stores7290027600007-000-20261220-020.gz             (Shufersal: shortened time)
  Stores7290696200003-000-20261220060101-060101.gz    (Victory)
  Stores7290055700007-000-20261220-000100.xml         (Carrefour: not compressed)
"""

import re
from dataclasses import dataclass

TYPES = {"stores": "stores", "storesfull": "stores", "price": "price", "pricefull": "pricefull",
         "promo": "promo", "promofull": "promofull"}

_NAME = re.compile(
    r"^(storesfull|stores|pricefull|price|promofull|promo)(\d{13})-(\d{3})(?:-(\d{3}))?"
    r"-(\d{8})-?(\d{0,6})", re.IGNORECASE)


@dataclass(frozen=True)
class FileName:
    kind: str           # stores | price | pricefull | promo | promofull
    chain_id: str       # 13 digits
    sub_chain: str      # "1" (leading zeros removed); "" for Stores files
    store_id: str       # "1"; "" for Stores files
    stamp: str          # "2026-12-20T03:00" (Israel local time, as published)
    name: str

    @property
    def sort_key(self):
        return self.stamp


def parse(name):
    """Returns a FileName, or None when the name does not follow the convention."""
    base = name.rsplit("/", 1)[-1]
    m = _NAME.match(base)
    if not m:
        return None
    kind, chain, first, second, date, time = m.groups()
    kind = TYPES[kind.lower()]
    if kind == "stores" or second is None:
        sub, store = "", ""
    else:
        sub, store = str(int(first)), str(int(second))
    time = (time or "")[:4].ljust(4, "0")
    stamp = f"{date[0:4]}-{date[4:6]}-{date[6:8]}T{time[0:2]}:{time[2:4]}"
    return FileName(kind, chain, sub, store, stamp, base)


def latest_per_store(names, kind):
    """From many file names, keep the newest of one kind for each store."""
    best = {}
    for parsed in filter(None, (parse(n) for n in names)):
        if parsed.kind != kind:
            continue
        key = (parsed.chain_id, parsed.store_id)
        if key not in best or parsed.stamp > best[key].stamp:
            best[key] = parsed
    return best
