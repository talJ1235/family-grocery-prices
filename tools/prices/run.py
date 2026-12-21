"""Builds the national catalog and per-branch price files.

    python -I tools/prices/run.py --out <empty folder>

Options: --chains shufersal,carrefour,victory   --max-stores 3 (quick test)
         --delay 1.0 (seconds between requests)  --no-promos

Python 3.10+ standard library only. Nothing downloaded is written to disk except the output.
"""

import argparse
import os
import sys

# Run with `python -I`, which does not put this folder on the import path; add it explicitly.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from pricetool import net, pipeline, sources  # noqa: E402


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", required=True, help="output folder (created; must be empty)")
    parser.add_argument("--chains", default=",".join(sources.ALL))
    parser.add_argument("--max-stores", type=int, default=None)
    parser.add_argument("--delay", type=float, default=1.0)
    parser.add_argument("--no-promos", action="store_true")
    args = parser.parse_args(argv)

    if sys.stdout.encoding and sys.stdout.encoding.lower() != "utf-8":
        sys.stdout.reconfigure(encoding="utf-8")
    if os.path.exists(args.out) and os.listdir(args.out):
        parser.error(f"{args.out} is not empty")
    os.makedirs(args.out, exist_ok=True)

    keys = [k.strip() for k in args.chains.split(",") if k.strip()]
    unknown = [k for k in keys if k not in sources.ALL]
    if unknown:
        parser.error(f"unknown chains: {', '.join(unknown)} (known: {', '.join(sources.ALL)})")
    chosen = [sources.ALL[k]() for k in keys]

    fetcher = net.Fetcher(delay_seconds=max(args.delay, 0.5))
    index = pipeline.run(chosen, fetcher, args.out, max_stores=args.max_stores,
                         promos=not args.no_promos, log=lambda m: print(m, flush=True))
    failed = [c["key"] for c in index["chains"] if c["status"] != "ok"]
    if len(failed) == len(chosen):
        print("every chain failed", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
