"""Construct isolated inputs for the paired, read-only proposal reviewers."""
from copy import deepcopy


def paired_packets(*, redacted_proposal, decision_ms, trailing_volatility, spread, dsp_forecast):
    """Inputs include the caller's frozen source timestamps, ages and availability."""
    common = dict(proposal=redacted_proposal, decision_ms=decision_ms,
                  trailing_volatility=trailing_volatility, spread=spread)
    control = deepcopy(common)
    assisted = deepcopy(common)
    assisted["dsp_forecast"] = deepcopy(dsp_forecast)
    return {"no_dsp": control, "assisted": assisted}


if __name__ == "__main__":
    import argparse
    import json
    from pathlib import Path

    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--input", type=Path, required=True, help="Frozen, redacted proposal packet JSON")
    cli.add_argument("--out", type=Path, required=True, help="New directory for the two review requests")
    args = cli.parse_args()
    pair = paired_packets(**json.loads(args.input.read_text()))
    args.out.mkdir(parents=True, exist_ok=False)
    for arm, packet in pair.items():
        (args.out / (arm + ".json")).write_text(json.dumps(packet, sort_keys=True, allow_nan=False) + "\n")
