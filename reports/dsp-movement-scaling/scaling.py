"""Run the registered training-row and tree-capacity factorial."""
import numpy as np

from warning_data import OUT, frame, matrix, setup, tree, verify_inputs, write_scores


def nested_rows(f):
    identified = np.flatnonzero(f.target.to_numpy() >= 0)
    original = np.sort(np.random.default_rng(20261206).choice(identified, 180_000, replace=False))
    remaining = np.setdiff1d(identified, original, assume_unique=True)
    more = np.random.default_rng(20261207).choice(remaining, 420_000, replace=False)
    assert len(identified) == 2_006_427
    return {"180k": original, "600k": np.sort(np.r_[original, more]), "all": identified}


def main():
    import json
    OUT.mkdir(exist_ok=True, parents=True)
    (OUT / "input-verification.json").write_text(json.dumps(verify_inputs(), indent=2) + "\n")
    setup()
    f = frame("train")
    y = f.target.to_numpy()
    outer = frame("outer")
    scores = {}
    tune = {}
    fits = []
    for features, reference in (("distance", "distance"), ("price", "patterns")):
        fit = matrix("train", features)
        test = matrix("outer", features)
        dev = matrix("tune", features)
        for size, rows in nested_rows(f).items():
            for capacity, turns, leaves in (("small", 40, 15), ("large", 80, 31)):
                name = f"{features}_{size}_{capacity}"
                test_sets = [test, dev] if name == "price_all_small" else [test]
                values, fit_row = tree(fit, y, rows, test_sets, turns, leaves)
                scores[name] = values[0]
                fits.append(dict(arm=name, **fit_row))
                if len(values) == 2:
                    tune[name] = values[1]
                if name.endswith("_180k_small"):
                    np.testing.assert_allclose(scores[name], outer[reference], rtol=0, atol=1e-12)
                print(name, fit_row, flush=True)
    write_scores("scaling", scores, fits, tune)


if __name__ == "__main__":
    main()
