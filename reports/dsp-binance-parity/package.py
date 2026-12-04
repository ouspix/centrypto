"""Write the parity runtime to G: and verify each member after reading it back."""
import hashlib
from pathlib import Path
import tarfile

from replay import BASE, HERE
from common import dump, sha

ROOT = HERE.parents[1]
BACKUP = Path("/mnt/g/Backup/Centrypto-DSP-binance-parity-20261204")


def package(base=BASE, backup=BACKUP, manifest="ARTIFACTS.json", extra=()):
    if not backup.parent.is_dir():
        raise FileNotFoundError(backup.parent)
    backup.mkdir(exist_ok=True)
    target = backup / "runtime.tar"
    partial = backup / "runtime.tar.partial"
    members = {}
    with tarfile.open(partial, mode="w") as archive:
        paths = {p for p in base.rglob("*") if p.is_file()} | set(extra)
        for path in sorted(paths):
            name = str(path.relative_to(ROOT))
            members[name] = {"sha256": sha(path), "bytes": path.stat().st_size}
            archive.add(path, arcname=name)
    with tarfile.open(partial, mode="r") as archive:
        if set(archive.getnames()) != set(members):
            raise ValueError("archive member list mismatch")
        for entry in archive:
            with archive.extractfile(entry) as stream:
                checksum = hashlib.file_digest(stream, "sha256").hexdigest()
            if checksum != members[entry.name]["sha256"] or entry.size != members[entry.name]["bytes"]:
                raise ValueError(f"archive content mismatch: {entry.name}")
    partial.replace(target)
    receipt = {"archive": str(target), "archive_sha256": sha(target), "members": members}
    dump(HERE / manifest, receipt)
    dump(backup / manifest, receipt)
    print(f"Verified {len(members)} archived files on G: against the WSL runtime.")


if __name__ == "__main__":
    package()
