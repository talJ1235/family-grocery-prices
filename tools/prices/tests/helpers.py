import gzip
import os

SAMPLES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "samples")


def sample(name):
    with open(os.path.join(SAMPLES, name), "rb") as handle:
        return handle.read()


def gz(data):
    return gzip.compress(data)


class FakeFetcher:
    """Serves bytes from a dict {url: bytes}; records the order of requests."""

    def __init__(self, pages):
        self.pages = pages
        self.urls = []
        self.requests = 0

    def get(self, url, max_bytes=None):
        from pricetool.net import DownloadError
        self.urls.append(url)
        self.requests += 1
        if url not in self.pages:
            raise DownloadError(f"no fake page for {url}")
        return self.pages[url]
