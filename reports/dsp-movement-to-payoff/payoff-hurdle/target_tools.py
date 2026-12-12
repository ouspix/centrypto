"""Local digests and atomic research output."""
import hashlib
import json
from pathlib import Path
from tempfile import NamedTemporaryFile

def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream,"sha256").hexdigest()

def write_json(path,doc):
    with NamedTemporaryFile(dir=path.parent,prefix=path.name+".",suffix=".tmp",
                            mode="w",encoding="utf-8",delete=False) as stream:
        temp=Path(stream.name)
        stream.write(json.dumps(doc,indent=2,allow_nan=False)+"\n")
    temp.replace(path)
