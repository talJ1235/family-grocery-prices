"""Where each chain publishes its files. Only public download pages that need no login are used
(docs/PRICES_RESEARCH.md explains why the login portals are left out).

Each source lists files; the parsing of each listing is a plain function so it can be tested on a
saved sample without the network."""

import html
import json
import re
import urllib.parse
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from . import filenames


@dataclass
class FileRef:
    file: filenames.FileName
    url: str
    refresh: object = None      # callable -> fresh URL, for links that expire (Shufersal)

    def current_url(self):
        if self.refresh is not None and _expires_soon(self.url):
            return self.refresh() or self.url
        return self.url


def _expires_soon(url, margin=timedelta(minutes=3)):
    query = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
    expiry = query.get("se", [""])[0]
    if not expiry:
        return False
    try:
        when = datetime.strptime(expiry, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except ValueError:
        return False
    return when - datetime.now(timezone.utc) < margin


# ---------------------------------------------------------------- Shufersal

_SHUFERSAL_ROW_LINK = re.compile(r'<a href="(https://pricesprodpublic\.blob\.core\.windows\.net/[^"]+)"')
_SHUFERSAL_LAST_PAGE = re.compile(r'page=(\d+)">&gt;&gt;</a>')
_SHUFERSAL_PAGES = re.compile(r'[?&]amp;page=(\d+)"|[?&]page=(\d+)"')


def parse_shufersal_page(page_html):
    """-> (list of (file name, url), last page number)."""
    files = []
    for match in _SHUFERSAL_ROW_LINK.finditer(page_html):
        url = html.unescape(match.group(1))
        name = urllib.parse.urlsplit(url).path.rsplit("/", 1)[-1]
        files.append((name, url))
    last = _SHUFERSAL_LAST_PAGE.search(page_html)
    if last:
        last_page = int(last.group(1))
    else:
        numbers = [int(a or b) for a, b in _SHUFERSAL_PAGES.findall(page_html)]
        last_page = max(numbers, default=1)
    return files, last_page


class Shufersal:
    key = "shufersal"
    chain_id = "7290027600007"
    name = "שופרסל"
    base = "https://prices.shufersal.co.il/FileObject/UpdateCategory"
    categories = {"stores": 5, "pricefull": 2, "promofull": 4}
    max_pages = 60

    def list(self, fetcher, kind):
        refs = []
        cat = self.categories[kind]
        page, last_page = 1, 1
        while page <= min(last_page, self.max_pages):
            files, found_last = self._page(fetcher, cat, page)
            last_page = max(last_page, found_last)
            for name, url in files:
                parsed = filenames.parse(name)
                if parsed and parsed.kind == kind:
                    refs.append(FileRef(parsed, url, self._refresher(fetcher, cat, page, name)))
            if not files:
                break
            page += 1
        return refs

    def _page(self, fetcher, cat, page):
        url = f"{self.base}?catID={cat}" + (f"&page={page}" if page > 1 else "")
        return parse_shufersal_page(fetcher.get(url).decode("utf-8", "replace"))

    def _refresher(self, fetcher, cat, page, name):
        def refresh():
            files, _ = self._page(fetcher, cat, page)
            return next((url for n, url in files if n == name), None)
        return refresh


# ---------------------------------------------------------------- Carrefour

_CARREFOUR_PATH = re.compile(r"const\s+path\s*=\s*'([0-9]{8})'")
_CARREFOUR_FILES = re.compile(r"const\s+files\s*=\s*(\[.*?\])\s*;?\s*$", re.MULTILINE | re.DOTALL)


def parse_carrefour_index(page_html):
    """-> (date folder 'YYYYMMDD', list of file names)."""
    path = _CARREFOUR_PATH.search(page_html)
    files = _CARREFOUR_FILES.search(page_html)
    if not path or not files:
        return None, []
    try:
        entries = json.loads(files.group(1))
    except json.JSONDecodeError:
        return path.group(1), []
    names = [e["name"] for e in entries if isinstance(e, dict) and isinstance(e.get("name"), str)]
    return path.group(1), names


class Carrefour:
    key = "carrefour"
    chain_id = "7290055700007"
    name = "קרפור"
    base = "https://prices.carrefour.co.il/"

    def __init__(self):
        self._listing = None

    def list(self, fetcher, kind):
        if self._listing is None:
            self._listing = parse_carrefour_index(fetcher.get(self.base).decode("utf-8", "replace"))
        folder, names = self._listing
        refs = []
        for name in names:
            parsed = filenames.parse(name)
            if parsed and parsed.kind == kind and re.fullmatch(r"[A-Za-z0-9.\-]+", name):
                refs.append(FileRef(parsed, f"{self.base}{folder}/{name}"))
        return refs


# ---------------------------------------------------------------- Victory (laibcatalog)

def parse_laib_files(body):
    """laibcatalog getfiles JSON -> list of file names."""
    try:
        entries = json.loads(body)
    except json.JSONDecodeError:
        return []
    if not isinstance(entries, list):
        return []
    return [e["fileName"] for e in entries
            if isinstance(e, dict) and isinstance(e.get("fileName"), str)]


class Victory:
    key = "victory"
    chain_id = "7290696200003"
    name = "ויקטורי"
    base = "https://laibcatalog.co.il/webapi"

    def __init__(self):
        self._names = None

    def list(self, fetcher, kind):
        if self._names is None:
            body = fetcher.get(f"{self.base}/api/getfiles?edi={self.chain_id}")
            self._names = parse_laib_files(body.decode("utf-8", "replace"))
        refs = []
        for name in self._names:
            parsed = filenames.parse(name)
            if parsed and parsed.kind == kind and re.fullmatch(r"[A-Za-z0-9.\-]+", name):
                refs.append(FileRef(parsed, f"{self.base}/{self.chain_id}/{name}"))
        return refs


ALL = {"shufersal": Shufersal, "carrefour": Carrefour, "victory": Victory}
