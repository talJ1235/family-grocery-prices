"""Builds a national product catalog and per-branch price files from the price-transparency
files that Israeli supermarket chains must publish (see docs/PRICES_RESEARCH.md).

Python standard library only. Everything downloaded is treated as untrusted data.
"""

FORMAT_VERSION = 1
USER_AGENT = "FamilyGrocery/0.1 price-tool"
