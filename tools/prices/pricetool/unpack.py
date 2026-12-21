"""Turns a downloaded file into clean XML text, safely.

Downloaded files are untrusted: they may be gzip or zip bombs, use odd encodings, or contain
XML tricks. We never execute anything from them, we stop decompressing at a size limit, and we
refuse any XML with a DOCTYPE (that is where entity tricks live; real price files have none).
"""

import gzip
import io
import re
import xml.etree.ElementTree as ET
import zipfile

# The largest real PriceFull we saw was about 8 MB of XML. 300 MB stops a bomb long before it
# can hurt the machine.
MAX_XML_BYTES = 300 * 1024 * 1024
# A real gzip price file compresses about 10-20 times. Far more than that is suspicious.
MAX_RATIO = 200


class UnsafeFileError(Exception):
    pass


def decompress(data, max_bytes=MAX_XML_BYTES):
    """Returns the raw XML bytes from gzip, zip or plain data."""
    if data[:2] == b"\x1f\x8b":
        return _read_limited(gzip.GzipFile(fileobj=io.BytesIO(data)), len(data), max_bytes)
    if data[:4] == b"PK\x03\x04":
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            members = [m for m in archive.infolist() if not m.is_dir()]
            if len(members) != 1:
                raise UnsafeFileError(f"zip with {len(members)} files; expected exactly one")
            member = members[0]
            if member.file_size > max_bytes:
                raise UnsafeFileError(f"zip member too large ({member.file_size} bytes)")
            with archive.open(member) as handle:
                return _read_limited(handle, len(data), max_bytes)
    if len(data) > max_bytes:
        raise UnsafeFileError("file too large")
    return data


def _read_limited(handle, compressed_size, max_bytes):
    limit = min(max_bytes, max(compressed_size, 1) * MAX_RATIO)
    chunks, total = [], 0
    while True:
        chunk = handle.read(1024 * 1024)
        if not chunk:
            break
        total += len(chunk)
        if total > limit:
            raise UnsafeFileError(f"decompressed size passed {limit} bytes (bomb guard)")
        chunks.append(chunk)
    return b"".join(chunks)


_DECLARATION = re.compile(r"^\s*<\?xml[^>]*\?>", re.IGNORECASE)


def to_text(raw):
    """Decodes XML bytes. Chains use UTF-8 (with or without BOM), UTF-16 with BOM, and a few
    old files use Windows-1255 (Hebrew)."""
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        text = raw.decode("utf-16")
    elif raw[:3] == b"\xef\xbb\xbf":
        text = raw[3:].decode("utf-8")
    else:
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            text = raw.decode("cp1255", "replace")
    return _DECLARATION.sub("", text, count=1).lstrip("\ufeff")


def parse_xml(data):
    """Downloaded bytes (gz/zip/plain) -> ElementTree root. Refuses DOCTYPE and entities."""
    text = to_text(decompress(data))
    head = text[:4096].upper()
    if "<!DOCTYPE" in head or "<!ENTITY" in text.upper():
        raise UnsafeFileError("XML with DOCTYPE/ENTITY refused")
    try:
        return ET.fromstring(text)
    except ET.ParseError as e:
        raise UnsafeFileError(f"not valid XML: {e}") from None
