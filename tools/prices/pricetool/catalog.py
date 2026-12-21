"""Merges the products of every branch of every chain into one national catalog, keyed by
barcode.

Each chain first settles on its own description (the one most of its branches use). Then each
chain gets one vote, so a chain with 400 branches does not outvote one with 70. On a tie the
longer name wins, because chains often cut names to 20 characters.

Chains abbreviate names in their own way ("שוק.מריר לינדט 70% 100ג" vs "לינדט אקסלנס 70% 100"),
so different spellings are normal. A barcode is listed as a *conflict* (for a person to look at)
only when chains seem to describe different products: names with no word in common, or sizes
that differ by more than 10%."""

import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from decimal import Decimal

from . import normalize as n


@dataclass
class CatalogEntry:
    barcode: str
    name: str
    manufacturer: str
    quantity: str
    unit: str
    unit_of_measure: str
    weighted: bool
    chains: int


_FIELDS = ("name", "maker", "size", "measure", "weighted")


class CatalogBuilder:
    """Call add() for every item of one chain, then finish_chain(); repeat per chain; then build().
    Only one chain's detailed votes are kept in memory at a time."""

    def __init__(self):
        self._current_chain = None
        self._current = defaultdict(lambda: {f: Counter() for f in _FIELDS})
        # barcode -> {chain: {field: winning value}}
        self._chains = defaultdict(dict)

    def add(self, chain_id, item):
        if self._current_chain not in (None, chain_id):
            self.finish_chain()
        self._current_chain = chain_id
        votes = self._current[item.barcode]
        votes["name"][item.name] += 1
        if item.manufacturer:
            votes["maker"][item.manufacturer] += 1
        if item.quantity and item.unit:
            votes["size"][(item.quantity, item.unit)] += 1
        if item.unit_of_measure:
            votes["measure"][item.unit_of_measure] += 1
        votes["weighted"][item.weighted] += 1

    def finish_chain(self):
        for barcode, votes in self._current.items():
            self._chains[barcode][self._current_chain] = {
                f: (_winner(votes[f]) if votes[f] else None) for f in _FIELDS}
        self._current = defaultdict(lambda: {f: Counter() for f in _FIELDS})
        self._current_chain = None

    def __len__(self):
        return len(set(self._chains) | set(self._current))

    def build(self):
        """-> (list of CatalogEntry sorted by barcode, list of conflicts)."""
        if self._current_chain is not None:
            self.finish_chain()
        entries, conflicts = [], []
        for barcode in sorted(self._chains):
            per_chain = self._chains[barcode]
            chosen = {f: _vote([v[f] for v in per_chain.values() if v[f] is not None])
                      for f in _FIELDS}
            size = chosen["size"] or ("", "")
            entries.append(CatalogEntry(
                barcode=barcode,
                name=chosen["name"],
                manufacturer=chosen["maker"] or "",
                quantity=size[0],
                unit=size[1],
                unit_of_measure=chosen["measure"] or "",
                weighted=bool(chosen["weighted"]),
                chains=len(per_chain),
            ))
            conflict = _conflict(barcode, per_chain)
            if conflict:
                conflicts.append(conflict)
        return entries, conflicts


def _winner(counter):
    """Most votes; ties go to the longer value, then a fixed order."""
    return max(counter.items(), key=lambda kv: (kv[1], len(str(kv[0])), str(kv[0])))[0]


def _vote(values):
    return _winner(Counter(values)) if values else None


_WORD = re.compile(r"[^\W\d_]{2,}")


def _words(name):
    return set(_WORD.findall(n.name_key(name)))


_BASE = {"g": ("mass", Decimal(1)), "kg": ("mass", Decimal(1000)),
         "ml": ("volume", Decimal(1)), "l": ("volume", Decimal(1000))}


def _base_size(size):
    quantity, unit = size
    if unit not in _BASE:
        return None
    family, factor = _BASE[unit]
    try:
        return family, Decimal(quantity) * factor
    except ArithmeticError:
        return None


def _conflict(barcode, per_chain):
    if len(per_chain) < 2:
        return None
    names = {chain: v["name"] for chain, v in per_chain.items()}
    sizes = {chain: v["size"] for chain, v in per_chain.items() if v["size"]}
    reasons = {}
    word_sets = [_words(name) for name in names.values()]
    if all(word_sets) and any(not (a & b) for i, a in enumerate(word_sets) for b in word_sets[i + 1:]):
        reasons["names"] = sorted(set(names.values()))
    bases = [b for b in (_base_size(s) for s in sizes.values()) if b]
    if len(bases) > 1:
        families = {f for f, _ in bases}
        amounts = [a for _, a in bases]
        if len(families) > 1 or (min(amounts) > 0 and max(amounts) / min(amounts) > Decimal("1.1")):
            reasons["sizes"] = sorted({f"{q} {u}" for q, u in sizes.values()})
    if not reasons:
        return None
    return {"b": barcode, **reasons}
