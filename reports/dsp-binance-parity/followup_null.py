"""Repeat the original RV pseudo-market refits with parity outcome coverage."""
from functools import wraps
from contextlib import contextmanager
import json
import numpy as np

from followup_labels import OUT
import synthetic

original_setup = synthetic.setup


@wraps(original_setup)
def parity_setup():
    p, origin, asset, design, labels, ready = original_setup()
    labels, ready = labels.copy(), ready.copy()
    with np.load(OUT / "labels.npz") as version:
        rows = version["row"]
        y = labels[:, 5].reshape(p["active"].shape)
        t = ready[:, 5].reshape(y.shape)
        np.testing.assert_array_equal(y[rows],version["original_label"][:,:,5])
        np.testing.assert_array_equal(t[rows],version["original_ready"][:,:,5])
        y[rows] = version["parity_label"][:,:,5]
        t[rows] = version["parity_ready"][:,:,5]
    return p, origin, asset, design, labels, ready


def ledger(test, status, **detail):
    with (OUT / "synthetic-attempts.jsonl").open("a") as f:
        f.write(json.dumps(dict(test=test,status=status,**detail))+"\n")


@contextmanager
def attempt(test, **detail):
    ledger(test,"started",**detail)
    try:
        yield
    except Exception as error:
        ledger(test,"failed",error=str(error),**detail)
        raise
    else:
        ledger(test,"completed",**detail)


if __name__ == "__main__":
    synthetic.setup = parity_setup
    synthetic.OUT = OUT
    synthetic.attempt = attempt
    synthetic.ledger = ledger
    synthetic.run()
