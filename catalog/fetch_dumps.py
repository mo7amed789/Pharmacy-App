# -*- coding: utf-8 -*-
"""Download the public data dumps used by the reference catalog (stdlib only).

The dumps are large (openFDA NDC ~27 MB, the two Open*Facts files tens to
hundreds of MB) so they are NOT committed: each machine fetches them once
into catalog/ and catalog/build_reference_catalog.py reads them from there.

    py catalog/fetch_dumps.py             # the NDC archive only (smallest, needed by tests)
    py catalog/fetch_dumps.py --all       # NDC + both Open*Facts dumps
    py catalog/fetch_dumps.py --all --force   # re-download even if present
    py catalog/fetch_dumps.py --dry-run   # only print what would happen

Downloads write to a ".part" file and are renamed when complete, so an
interrupted run never leaves a half file that looks finished. Each file is
checked afterwards: the NDC archive must open as a zip, the JSONL dumps must
start with a "{" line. Exit code 0 on success, 1 if any file failed.
"""
import argparse
import os
import sys
import time
import urllib.request
import zipfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CATALOG = os.path.join(BASE, "catalog")

FDA_URL = "https://download.open.fda.gov/drug/ndc/drug-ndc-0001-of-0001.json.zip"
DUMPS = {
    "Open Beauty Facts": "https://static.openbeautyfacts.org/data/openbeautyfacts-products.jsonl.gz",
    "Open Products Facts": "https://static.openproductsfacts.org/data/openproductsfacts-products.jsonl.gz",
}
EXTRA_URLS = list(DUMPS.values())          # only with --all
NDC_NAME = os.path.basename(FDA_URL)
USER_AGENT = "pharmacy-enterprise-fetch/1.0 (+catalog build)"


def human(n):
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return ("%.0f %s" if unit == "B" else "%.1f %s") % (n, unit)
        n /= 1024.0


def download(url, dest, timeout=120):
    """Fetch `url` into `dest` atomically; return the byte count."""
    tmp = dest + ".part"
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    start = time.time()
    done = 0
    with urllib.request.urlopen(req, timeout=timeout) as resp, open(tmp, "wb") as fh:
        total = int(resp.headers.get("Content-Length") or 0)
        while True:
            chunk = resp.read(1024 * 256)
            if not chunk:
                break
            fh.write(chunk)
            done += len(chunk)
            if total and sys.stdout.isatty():
                pct = 100.0 * done / total
                sys.stdout.write("\r  %5.1f%% of %s" % (pct, human(total)))
                sys.stdout.flush()
    if sys.stdout.isatty():
        sys.stdout.write("\r")
    if total and done != total:
        os.replace(tmp, tmp + ".incomplete")
        raise IOError("short read: got %d of %d bytes" % (done, total))
    os.replace(tmp, dest)
    return done


def looks_valid(path):
    """Cheap integrity check: a zip must open, a jsonl.gz must start with '{'."""
    if path.lower().endswith(".zip"):
        try:
            with zipfile.ZipFile(path) as z:
                return bool(z.namelist())
        except Exception:
            return False
    try:
        import gzip
        with gzip.open(path, "rt", encoding="utf-8", errors="replace") as fh:
            return fh.read(1).strip() == "{"
    except Exception:
        return False


def main(argv=None):
    ap = argparse.ArgumentParser(description="Download the public reference-catalog dumps.")
    ap.add_argument("--all", action="store_true", help="also fetch the two Open*Facts dumps (~1.2 GB)")
    ap.add_argument("--force", action="store_true", help="re-download files that already exist")
    ap.add_argument("--dry-run", action="store_true", help="print the plan and exit")
    args = ap.parse_args(argv)

    os.makedirs(CATALOG, exist_ok=True)
    urls = [FDA_URL] + (EXTRA_URLS if args.all else [])
    failures = 0
    for url in urls:
        dest = os.path.join(CATALOG, os.path.basename(url))
        if os.path.exists(dest) and not args.force:
            ok = looks_valid(dest)
            print("have  %s (%s)%s" % (os.path.basename(dest),
                                       human(os.path.getsize(dest)),
                                       "" if ok else "  <-- INVALID, use --force"))
            failures += 0 if ok else 1
            continue
        if args.dry_run:
            print("would download %s -> %s" % (url, dest))
            continue
        print("get   %s" % url)
        try:
            size = download(url, dest)
        except Exception as exc:
            print("  FAILED: %s" % exc)
            failures += 1
            continue
        if looks_valid(dest):
            print("  ok    %s (%s)" % (os.path.basename(dest), human(size)))
        else:
            print("  BAD   %s downloaded but does not look valid" % os.path.basename(dest))
            failures += 1
    if not args.all and not args.dry_run:
        print("\n(two Open*Facts dumps skipped; use --all to fetch them)")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
