"""Writes the published files: compact gzipped JSON with a version field, plus a small index.json.

Layout (all paths relative to the output folder, which becomes the GitHub Pages site):
  index.json                          chains, branches (with city), file names, generated time
  catalog-0.json.gz, catalog-1...     national catalog, split so no file passes the size limit
  catalog-conflicts.json.gz           barcodes where chains disagree, for a person to check
  chains/<chainId>/chain.json.gz      the most common price of each product in the chain
  chains/<chainId>/<storeId>.json.gz  one branch's prices
"""

import gzip
import json
import os
from datetime import date, datetime, timedelta, timezone

from . import FORMAT_VERSION

# GitHub Pages has no per-file limit but warns about big files; stay well below 50 MB.
MAX_FILE_BYTES = 45 * 1024 * 1024
CATALOG_CHUNK_ITEMS = 50_000


class OutputTooLarge(Exception):
    pass


def write_json_gz(folder, relative_path, payload):
    path = os.path.join(folder, *relative_path.split("/"))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    data = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    # mtime=0 so the same data gives the same bytes (no needless changes between runs).
    compressed = gzip.compress(data, compresslevel=9, mtime=0)
    if len(compressed) > MAX_FILE_BYTES:
        raise OutputTooLarge(f"{relative_path} would be {len(compressed)} bytes")
    with open(path, "wb") as handle:
        handle.write(compressed)
    return len(compressed)


def write_index(folder, payload):
    path = os.path.join(folder, "index.json")
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, separators=(",", ":"))


def header(kind, generated, **extra):
    return {"v": FORMAT_VERSION, "kind": kind, "generated": generated, **extra}


def utc_now_text():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def israel_now_text(now_utc=None):
    """Israel local time 'YYYY-MM-DDTHH:MM', the same clock the chains use in their files.
    Uses the system time-zone data when present, otherwise Israel's daylight-saving rule."""
    now_utc = now_utc or datetime.now(timezone.utc)
    try:
        from zoneinfo import ZoneInfo
        local = now_utc.astimezone(ZoneInfo("Asia/Jerusalem"))
    except Exception:
        local = now_utc + timedelta(hours=3 if _israel_summer(now_utc) else 2)
    return local.strftime("%Y-%m-%dT%H:%M")


def _israel_summer(now_utc):
    """Summer time: from the Friday before the last Sunday of March to the last Sunday of October."""
    year = now_utc.year

    def last_sunday(month):
        day = date(year, month, 31)
        return day - timedelta(days=(day.weekday() + 1) % 7)

    start = datetime.combine(last_sunday(3) - timedelta(days=2), datetime.min.time(),
                             timezone.utc)
    end = datetime.combine(last_sunday(10), datetime.min.time(), timezone.utc)
    return start <= now_utc < end
