"""Freeze the hypothesis and exact collector/evaluator before the first connection."""
import hashlib
import importlib.metadata
import json

from rules import HERE,epoch
from shadow import now

FILES=("REGISTRATION.json","PROTOCOL.md","rules.py","shadow.py","evaluate.py","test_shadow.py")


if __name__=="__main__":
    t=now()
    assert t<epoch("warmup_utc")
    receipt=dict(seal_ms=t,websockets_version=importlib.metadata.version("websockets"),
                 sha256={k:hashlib.sha256((HERE/k).read_bytes()).hexdigest() for k in FILES})
    with (HERE/"FROZEN.json").open("x") as f:
        f.write(json.dumps(receipt,sort_keys=True,indent=2)+"\n")
