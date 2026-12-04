# Archive recovery

The 668,528,640-byte archive is at `G:\Backup\Centrypto-DSP-proposal-review-20261204\runtime.tar`. All 50 members were read back and checked independently against their pre-archive SHA-256 digests. The [artifact manifest](ARTIFACTS.json) records the archive hash and each member's size and digest.

The member names are repository-relative. Restore into a fresh checkout of this report to avoid overwriting a running research environment. The archive has the bounded learning run and exact refit inputs. It also has the archived baseline and GRU tapes needed by the independent verification. The existing shadow ledger and the live application journal are outside this archive. The latter is represented by outcome-blind aggregates and an anonymized manifest of the 13 selected keys.

```bash
ARC=/mnt/g/Backup/Centrypto-DSP-proposal-review-20261204
(cd "$ARC" && sha256sum -c SHA256SUMS)
tar -xf "$ARC/runtime.tar" --keep-old-files
python3 - <<'PY'
from pathlib import Path
import hashlib
import json

manifest = json.loads(Path("reports/dsp-proposal-review/ARTIFACTS.json").read_text())
for name, record in manifest["members"].items():
    path = Path(name)
    assert path.stat().st_size == record["bytes"], name
    with path.open("rb") as file:
        assert hashlib.file_digest(file, "sha256").hexdigest() == record["sha256"], name
print(f"Verified {len(manifest['members'])} restored members")
PY
```

The run used Python 3.12 and PyTorch 2.7.1 with CUDA 12.8. The learner also needs NumPy, pandas and a Parquet engine. The audit needs Psycopg 3 and the checkpoint application database configuration. The recorded program options and commands are in the [research report](README.md).

## Revised entry-condition census

The original runtime archive preserves the first census. The audited candidate ledger, with verbatim entry conditions and unresolved statuses, is in the sibling `review-fixes/journal-opportunity-keys.csv`. The updated aggregate is in the repository. Verify the supplemental ledger from the repository root with:

```bash
DIGEST=$(realpath reports/dsp-proposal-review/evidence/review-census.sha256)
(cd /mnt/g/Backup/Centrypto-DSP-proposal-review-20261204/review-fixes && sha256sum -c "$DIGEST")
```
