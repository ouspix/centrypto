"""Fingerprint the historical inputs only. The prospective ledger is never opened."""
import argparse
from datetime import datetime, timezone
from hashlib import file_digest, sha256
import json
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[3]
RT = ROOT / ".runtime/dsp-v3"
REPORT = Path(__file__).resolve().parent
PATTERNS = {
    "corrected_core": ["zip-extension/panel/*", "november-gap/boundary/dataset/*",
        "five-minute-14/indices.npz", "five-minute-14/splits.json", "five-minute-14/config.json",
        "continuation-20261202/execution/minutes.parquet", "zip-extension/vol.npy",
        "zip-extension/path-risk/outcomes.npz", "continuation-20261202/pilot/*-events.parquet"],
    "source_lineage": ["five-minute-14/dataset/*", "five-minute-14/flow/*.parquet",
        "full-history/full-dataset/bars.csv.gz", "public-history/raw/candles/*.parquet",
        "public-history/raw/funding/*.parquet","public-history/raw/interest/*.parquet",
        "public-history/download-manifest.json", "crypto-roster-14/raw/*.json",
        "crypto-roster-14/raw/interest-extension/*", "crypto-roster-14/staging/*.parquet",
        "crypto-roster-14/dataset/*", "cross-market/raw/*", "cross-market/market-context.parquet",
        "november-gap/raw/*", "november-gap/boundary/5m-TRUMP-20261117T2355Z.json",
        "november-gap/charter.json","november-gap/minute-checks.parquet", "november-gap/boundary/charter.json",
        "november-gap/analysis-with-boundary/venue-price-check.json", "five-minute-14/CHARTER.md"],
    "auxiliary": ["zip-extension/books/*.parquet", "zip-extension/books/*.json",
        "zip-extension/books/available.npy", "zip-extension/news/available.npy", "zip-extension/news/events.csv",
        "zip-extension/news/protocol.json", "zip-extension/news/raw.json", "zip-extension/news/encoded/*",
        "zip-extension/news/support.json", "zip-extension/manifest.json"]
}


def hashes():
    entries = {}
    for family, patterns in PATTERNS.items():
        for pattern in patterns:
            paths = [p for p in sorted(RT.glob(pattern)) if p.is_file()]
            if not paths:
                raise FileNotFoundError(pattern)
            for path in paths:
                with path.open('rb') as f:
                    digest = file_digest(f,'sha256').hexdigest()
                entries[str(path.relative_to(ROOT))] = dict(group=family, bytes=path.stat().st_size, sha256=digest)
    return entries


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--verify',action='store_true')
    args=parser.parse_args()
    file=REPORT/'frozen-inputs.json'
    entries=hashes()
    combined=sha256(json.dumps(entries,sort_keys=True,separators=(',',':')).encode()).hexdigest()
    if args.verify:
        old=json.loads(file.read_text())
        if old['files']!=entries or old['digest']!=combined:
            raise ValueError('Historical input fingerprints changed; stop')
    else:
        with file.open('x') as out:
            json.dump(dict(frozen_utc=datetime.now(timezone.utc).isoformat(),
                           checkout=subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip(),
                           root='/srv/centrypto-checkpoint',digest=combined,files=entries),out,indent=2)
            out.write('\n')
    print(len(entries),combined)


if __name__=='__main__':
    main()
