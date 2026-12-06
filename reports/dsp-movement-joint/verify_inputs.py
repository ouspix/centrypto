"""Refuse unregistered source vintages, including rebuilt scaling scratch matrices."""
import json
from dataset import HERE, ROOT, digest


def main():
    hashes = json.loads((HERE/"evidence/input-hashes.json").read_text())
    for name, sha in hashes.items():
        p = ROOT/name
        if not p.is_file() or digest(p) != sha:
            raise ValueError(f"Restore the registered input {name}. See RECOVERY.md.")
    print(f"Verified {len(hashes)} historical input digests.")


if __name__=="__main__":
    main()
