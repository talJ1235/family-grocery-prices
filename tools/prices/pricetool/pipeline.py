"""Downloads, parses and writes everything for the chosen chains."""

from collections import Counter, defaultdict

from . import FORMAT_VERSION, filenames, output, parse, unpack
from .catalog import CatalogBuilder
from .net import DownloadError

STORE_FIELDS = ["b", "p", "up", "t", "pp", "pe"]
CHAIN_FIELDS = ["b", "p", "n"]
CATALOG_FIELDS = ["b", "name", "maker", "qty", "unit", "um", "w", "chains"]


def latest(refs):
    """Newest FileRef per store."""
    best = {}
    for ref in refs:
        key = ref.file.store_id
        if key not in best or ref.file.stamp > best[key].file.stamp:
            best[key] = ref
    return best


def run(sources, fetcher, out_dir, max_stores=None, promos=True, log=print):
    generated = output.utc_now_text()
    now_local = output.israel_now_text()
    catalog = CatalogBuilder()
    chains = []
    for source in sources:
        log(f"== {source.name} ({source.chain_id})")
        try:
            chains.append(_run_chain(source, fetcher, out_dir, catalog, generated, now_local,
                                     max_stores, promos, log))
        except (DownloadError, unpack.UnsafeFileError, OSError, ValueError) as e:
            # One chain failing (site down, blocked, changed format) must not stop the others.
            log(f"   FAILED: {e}")
            chains.append({"id": source.chain_id, "key": source.key, "name": source.name,
                           "status": "failed", "error": str(e)[:200], "stores": []})
        catalog.finish_chain()

    entries, conflicts = catalog.build()
    catalog_files = []
    for start in range(0, max(len(entries), 1), output.CATALOG_CHUNK_ITEMS):
        chunk = entries[start:start + output.CATALOG_CHUNK_ITEMS]
        name = f"catalog-{len(catalog_files)}.json.gz"
        output.write_json_gz(out_dir, name, output.header(
            "catalog", generated, fields=CATALOG_FIELDS,
            items=[[e.barcode, e.name, e.manufacturer, e.quantity, e.unit, e.unit_of_measure,
                    1 if e.weighted else 0, e.chains] for e in chunk]))
        catalog_files.append(name)
    output.write_json_gz(out_dir, "catalog-conflicts.json.gz",
                         output.header("conflicts", generated, items=conflicts))

    index = {
        "v": FORMAT_VERSION,
        "generated": generated,
        "timezone": "Asia/Jerusalem",
        "note": "Prices as published by the chains under the Israeli price-transparency "
                "regulations. Times in files are Israel local time.",
        "catalog": {"files": catalog_files, "items": len(entries),
                    "conflictsFile": "catalog-conflicts.json.gz", "conflicts": len(conflicts)},
        "chains": chains,
    }
    output.write_index(out_dir, index)
    log(f"== catalog: {len(entries)} products, {len(conflicts)} conflicts; "
        f"{fetcher.requests} requests")
    return index


def _run_chain(source, fetcher, out_dir, catalog, generated, now_local, max_stores, promos, log):
    stores_refs = source.list(fetcher, "stores")
    if not stores_refs:
        raise ValueError("no Stores file listed")
    stores_ref = max(stores_refs, key=lambda r: r.file.stamp)
    stores_file = parse.parse_stores(unpack.parse_xml(fetcher.get(stores_ref.current_url())))
    known = {s.store_id: s for s in stores_file.stores}
    log(f"   stores file {stores_ref.file.name}: {len(known)} branches")

    price_refs = latest(source.list(fetcher, "pricefull"))
    promo_refs = latest(source.list(fetcher, "promofull")) if promos else {}
    store_ids = sorted(price_refs, key=lambda s: int(s) if s.isdigit() else 0)
    if max_stores:
        store_ids = store_ids[:max_stores]
    log(f"   {len(price_refs)} PriceFull files, {len(promo_refs)} PromoFull files; "
        f"processing {len(store_ids)}")

    chain_votes = defaultdict(Counter)
    stores_out, file_times = [], []
    for store_id in store_ids:
        ref = price_refs[store_id]
        try:
            prices = parse.parse_prices(unpack.parse_xml(fetcher.get(ref.current_url())))
            promo_map = {}
            if store_id in promo_refs:
                try:
                    promo_root = unpack.parse_xml(fetcher.get(promo_refs[store_id].current_url()))
                    promo_map = parse.parse_promos(promo_root, now_local)
                except (DownloadError, unpack.UnsafeFileError) as e:
                    log(f"   store {store_id}: promotions skipped ({e})")
        except (DownloadError, unpack.UnsafeFileError) as e:
            log(f"   store {store_id}: skipped ({e})")
            continue

        rows, seen = [], set()
        for item in prices.items:
            if item.barcode in seen:
                continue
            seen.add(item.barcode)
            catalog.add(source.chain_id, item)
            chain_votes[item.barcode][item.price] += 1
            promo = promo_map.get(item.barcode)
            # A "promotion" that is not cheaper than the shelf price is not shown.
            promo_price = promo.price if promo and promo.price < item.price else None
            rows.append([item.barcode, item.price, item.unit_price, item.updated or None,
                         promo_price, promo.ends if promo_price else None])

        relative = f"chains/{source.chain_id}/{store_id}.json.gz"
        output.write_json_gz(out_dir, relative, output.header(
            "store", generated, chain=source.chain_id, store=store_id,
            sub=ref.file.sub_chain, sourceFile=ref.file.name, fileTime=ref.file.stamp,
            fields=STORE_FIELDS, items=rows))
        info = known.get(store_id)
        stores_out.append({
            "id": store_id,
            "sub": ref.file.sub_chain,
            "name": info.name if info else "",
            "city": info.city if info else "",
            "address": info.address if info else "",
            "type": info.store_type if info else "",
            "file": relative,
            "fileTime": ref.file.stamp,
            "items": len(rows),
        })
        file_times.append(ref.file.stamp)
        log(f"   store {store_id}: {len(rows)} prices ({prices.skipped} rows skipped), "
            f"{len(promo_map)} promotions")

    if not stores_out:
        raise ValueError("no branch could be processed")

    chain_rows = []
    for barcode in sorted(chain_votes):
        votes = chain_votes[barcode]
        # The most common price in the chain; on a tie the lower one (never round up a guess).
        price = max(votes.items(), key=lambda kv: (kv[1], -kv[0]))[0]
        chain_rows.append([barcode, price, sum(votes.values())])
    chain_relative = f"chains/{source.chain_id}/chain.json.gz"
    # The chain price is only as fresh as the oldest branch file behind it.
    chain_time = min(file_times)
    output.write_json_gz(out_dir, chain_relative, output.header(
        "chain", generated, chain=source.chain_id, stores=len(stores_out), fileTime=chain_time,
        fields=CHAIN_FIELDS, items=chain_rows))

    return {"id": source.chain_id, "key": source.key,
            "name": stores_file.chain_name or source.name, "status": "ok",
            "chainFile": chain_relative, "fileTime": chain_time, "stores": stores_out}
