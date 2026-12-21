"""Polite downloading: one request at a time, a pause between requests, robots.txt honoured,
a hard size limit, and a generic User-Agent that names the tool (no contact details)."""

import time
import urllib.error
import urllib.parse
import urllib.request
import urllib.robotparser

from . import USER_AGENT

# A compressed price file is usually under 2 MB; 60 MB leaves a lot of room and still stops a
# runaway download.
MAX_DOWNLOAD_BYTES = 60 * 1024 * 1024


class DownloadError(Exception):
    pass


class Fetcher:
    """Downloads URLs one by one. Not thread-safe on purpose: we never want parallel requests."""

    def __init__(self, delay_seconds=1.0, timeout_seconds=60, retries=2,
                 max_bytes=MAX_DOWNLOAD_BYTES, log=print, opener=None, sleep=time.sleep):
        self.delay = delay_seconds
        self.timeout = timeout_seconds
        self.retries = retries
        self.max_bytes = max_bytes
        self.log = log
        self._opener = opener or urllib.request.build_opener()
        self._sleep = sleep
        self._last_request = 0.0
        self._robots = {}
        self.requests = 0

    def _wait_turn(self):
        gap = time.monotonic() - self._last_request
        if gap < self.delay:
            self._sleep(self.delay - gap)
        self._last_request = time.monotonic()

    def allowed(self, url):
        """True if the host's robots.txt allows our User-Agent to fetch this URL."""
        parts = urllib.parse.urlsplit(url)
        root = f"{parts.scheme}://{parts.netloc}"
        parser = self._robots.get(root)
        if parser is None:
            parser = urllib.robotparser.RobotFileParser()
            try:
                body = self._get(root + "/robots.txt", check_robots=False, max_bytes=512 * 1024)
                parser.parse(body.decode("utf-8", "replace").splitlines())
            except urllib.error.HTTPError as e:
                # Same rule as the standard library: 401/403 = everything forbidden,
                # any other error (usually 404) = no robots.txt = everything allowed.
                parser.parse(["User-agent: *", "Disallow: /"] if e.code in (401, 403) else [])
            except DownloadError:
                parser.parse([])
            self._robots[root] = parser
        return parser.can_fetch(USER_AGENT, url)

    def get(self, url, max_bytes=None):
        return self._get(url, check_robots=True, max_bytes=max_bytes or self.max_bytes)

    def _get(self, url, check_robots, max_bytes):
        if not url.startswith("https://") and not url.startswith("http://"):
            raise DownloadError(f"not an http(s) URL: {url[:80]}")
        if check_robots and not self.allowed(url):
            raise DownloadError(f"robots.txt disallows {url[:120]}")
        last_error = None
        for attempt in range(self.retries + 1):
            self._wait_turn()
            self.requests += 1
            request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT,
                                                           "Accept-Encoding": "identity"})
            try:
                with self._opener.open(request, timeout=self.timeout) as response:
                    length = response.headers.get("Content-Length")
                    if length and length.isdigit() and int(length) > max_bytes:
                        raise DownloadError(f"too large ({length} bytes): {url[:120]}")
                    body = response.read(max_bytes + 1)
                    if len(body) > max_bytes:
                        raise DownloadError(f"larger than {max_bytes} bytes: {url[:120]}")
                    return body
            except urllib.error.HTTPError as e:
                if e.code == 404 or e.code in (401, 403) or not check_robots:
                    raise
                last_error = e
            except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
                last_error = e
            if attempt < self.retries:
                self._sleep(5 * (attempt + 1))
        raise DownloadError(f"failed after {self.retries + 1} tries: {url[:120]} ({last_error})")
