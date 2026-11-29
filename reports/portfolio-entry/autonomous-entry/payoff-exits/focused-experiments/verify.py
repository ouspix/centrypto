"""Verify frozen inputs, model predictions, timing and reported economics from ledgers."""

import argparse
from collections import Counter
import csv
import gzip
from datetime import datetime, time
import math
import io
import json
import tarfile

import numpy as np

from run import (CAP, EARLY, FEE, HERE, HOUR, LIMITS, MINUTE, PARTICIPATION, START,
                 ZONE, file_hash, inputs_manifest, load, model, ms, save_json, sustained_trend)


def close(actual, expected):
    if np.isscalar(actual) and np.isscalar(expected):
        assert math.isclose(actual, expected, rel_tol=1e-10, abs_tol=1e-9), (actual, expected)
    else:
        np.testing.assert_allclose(actual, expected, rtol=1e-10, atol=1e-9)


def minute(utc):
    return (ms(utc) - START) // MINUTE


def populated_ledger(directory, phase):
    result = load(directory / (phase + "-results.json"))
    path = directory / (phase + "-ledger.csv.gz")
    assert result["checkpoint_sha256"] == file_hash(directory / "fit.json")
    assert result["ledger_sha256"] == file_hash(path)
    with gzip.open(path, "rt", encoding="utf-8", newline="") as source:
        records = list(csv.DictReader(source))
    rows = [r for r in records if not r["exclusion"]]
    assert len(records) == result["candidates"] and len(rows) == result["eligible"]
    assert Counter(r["exclusion"] for r in records if r["exclusion"]) == result["exclusions"]
    assert all(a["decision_utc"] < b["decision_utc"] for a, b in zip(records, records[1:]))
    return records, rows, result


def verify_times(records, result, tape, is_ndx):
    horizon = 60 if is_ndx else 30
    begin, end = map(ms, result["scope"])
    latencies, story_ids = [], set()
    for i, r in enumerate(records):
        at, scheduled, end_fill = map(ms, (r["decision_utc"], r["scheduled_exit_utc"], r["exit_utc"]))
        assert at == int(r["decision_ms"]) and begin <= at < end
        assert scheduled == at + MINUTE * horizon
        assert 0 <= end_fill - scheduled < MINUTE and (end_fill - START) % MINUTE == 0
        index = minute(r["decision_utc"])
        if not r["exclusion"]:
            assert end_fill < end
            target = math.log(tape[index + horizon - 1, 3] / float(r["reference"]))
            close(float(r["target_log_return"]), target)
        if is_ndx:
            cash = datetime.fromisoformat(r["cash_close"]).astimezone(ZONE)
            prior = datetime.fromisoformat(r["prior_cash_close"]).astimezone(ZONE)
            assert cash.date().isoformat() == r["ndx_current_date"] == r["day"]
            assert prior.date().isoformat() == r["ndx_previous_date"] < r["day"]
            assert cash.time() == time(13 if r["day"] in EARLY else 16)
            assert at == ms(r["cash_close"]) + 5 * MINUTE and r["ndx_available_asof_verified"] == "False"
            close(float(r["ndx_session"]), math.log(float(r["ndx_close"]) / float(r["ndx_previous_close"])))
            close(float(r["reference"]), tape[index - 1, 3])
        elif r["regulatory_onset"] == "1":
            assert r["news_covered"] == "True" and r["regulatory_active"] == "1"
            previous = records[i - 1]
            assert previous["news_covered"] == "True" and previous["regulatory_active"] == "0"
            assert at - int(previous["decision_ms"]) == 5 * MINUTE
            for key, pub, known in zip(r["story_ids"].split("|"), r["story_publication"].split("|"),
                                       r["story_availability"].split("|"), strict=True):
                assert ms(pub) <= ms(known) <= at <= ms(pub) + 2 * HOUR
                latencies.append((ms(known) - ms(pub)) / MINUTE)
                story_ids.add(key)
    detail = {"scheduled_exits_checked": len(records)}
    if latencies:
        detail.update(original_onset_rows=sum(r["regulatory_onset"] == "1" for r in records),
                      onset_story_ids=len(story_ids),
                      publication_to_archive_minutes_p50_p90_max=np.quantile(latencies, [.5, .9, 1]).tolist())
    return detail


def verify_market_inputs(rows, tape, btc, eth, is_ndx, scope):
    now = np.array([minute(r["decision_utc"]) for r in rows])
    def check(field, computed):
        np.testing.assert_allclose([float(r[field]) for r in rows], computed, atol=5e-7, rtol=2e-6)

    closes = tape[now - 1, 3]
    check("reference", closes)
    check("turnover", tape[now[:, None] - np.arange(5, 0, -1)[None, :], 4].sum(axis=1) * closes)
    if is_ndx:
        cash = np.array([minute(r["cash_close"]) for r in rows])
        prior = np.array([minute(r["prior_cash_close"]) for r in rows])
        for field, prices in (("eth", eth), ("btc", btc)):
            check(field + "_session", np.log(prices[cash - 1, 3] / prices[prior - 1, 3]))
            check(field + "_60m", np.log(prices[now - 1, 3] / prices[now - 61, 3]))
        history = eth[now[:, None] - np.arange(61, 0, -5)[None, :], 3]
        check("eth_vol_60m", np.diff(np.log(history), axis=1).std(axis=1))
        return

    check("btc_30m", np.log(closes / btc[now - 31, 3]))
    check("btc_5m", 100 * (closes / btc[now - 6, 3] - 1))
    check("btc_60m", 100 * (closes / btc[now - 61, 3] - 1))
    check("eth_60m", 100 * (eth[now - 1, 3] / eth[now - 61, 3] - 1))
    clock = (START + now * MINUTE) / HOUR % 24 * (2 * np.pi / 24)
    check("clock_sin", np.sin(clock))
    check("clock_cos", np.cos(clock))
    history = btc[now[:, None] - np.arange(241, 0, -5)[None, :], 3]
    returns = np.diff(np.log(history), axis=1)
    check("btc_vol_60m", returns[:, -12:].std(axis=1) * 100)
    prior_volatility = returns.std(axis=1)
    begin, end = map(minute, scope)
    origin = max(begin - 30, 0)
    part = btc[origin:end]
    gaps = np.r_[0, (~(np.isfinite(part[:, :4]) & (part[:, :4] > 0)).all(axis=1)).cumsum()]
    check("prior_trend", sustained_trend(part, gaps, now - origin - 30, 30, prior_volatility))


def verify_book(rows, predictions, key, stats, tape, flow, missing, delay, slip):
    sizes, net, mae, marked = [], [], [], []
    cash, closed, last_exit = 0., [], -1
    marked.append(cash)
    for r, prediction in zip(rows, predictions, strict=True):
        value = float(r[key + "_net"])
        size = float(r["size"])
        close(float(r[key + "_forecast_bps"]), prediction * 10000)
        close(size, min(CAP, LIMITS["maxOrderUsd"], LIMITS["maxInstrumentUsd"],
                        PARTICIPATION * float(r["turnover"])))
        now, end = minute(r["decision_utc"]), minute(r["exit_utc"])
        entry = now + 1 + delay
        assert missing[end // 60 + 1] == missing[entry // 60 + 1]
        expected = {}
        for sign in (-1, 1):
            exit_ratio = math.exp(prediction) * (1 - sign * slip) / (1 + sign * slip)
            expected[sign] = sign * (exit_ratio - 1) - FEE * (1 + exit_ratio)
        sign = max(expected, key=expected.get)
        paid = tape[entry, 0] * (1 + sign * slip)
        live = [(t, x) for t, x in closed if now - 1440 <= t <= now]
        day = ms(r["decision_utc"]) // (24 * HOUR)
        intraday = sum(x for t, x in live if (START + t * MINUTE) // (24 * HOUR) == day)
        if expected[sign] <= 0:
            status = "edge"
        elif now < last_exit:
            status = "occupied"
        elif min(intraday, sum(x for _, x in live)) <= -LIMITS["maxDailyLossUsd"]:
            status = "loss_limit"
        elif sign * (paid / float(r["reference"]) - 1) * 10000 > LIMITS["maxSlippageBps"]:
            status = "entry_slippage"
        else:
            status = "filled"
        assert r[key + "_status"] == status
        net.append(value)
        if status != "filled":
            assert value == 0.
            continue
        assert int(r[key + "_sign"]) == sign and minute(r[key + "_entry_utc"]) == entry
        assert now < entry < end
        sold = tape[end, 0] * (1 - sign * slip)
        qty = size / paid
        funding = -sign * qty * (flow[end // 60 + 1] - flow[entry // 60 + 1])
        fees = FEE * (size + qty * sold)
        low = np.min(np.r_[tape[entry:end, 2], tape[end, 0]])
        high = np.max(np.r_[tape[entry:end, 1], tape[end, 0]])
        adverse = max(0., (1 - low / paid) if sign == 1 else (high / paid - 1)) * 10000
        close([float(r[key + "_" + field]) for field in ("paid", "sold", "funding", "fees", "mae_bps")],
              [paid, sold, funding, fees, adverse])
        close(value, sign * qty * (sold - paid) - fees + funding)
        for tick in range(entry, end):
            carry = -sign * qty * (flow[tick // 60 + 1] - flow[entry // 60 + 1])
            marked.append(cash + sign * qty * (tape[tick, 0] - paid) - FEE * size + carry)
        cash += value
        marked.append(cash)
        last_exit = end
        closed.append((end, value))
        sizes.append(value / size * 10000)
        mae.append(adverse)
    assert len(rows) == stats["opportunities"] and len(sizes) == stats["executed"]
    assert Counter(r[key + "_status"] for r in rows) == stats["statuses"]
    assert sum(x > 0 for x in sizes) == stats["wins"]
    close([sum(net), (np.maximum.accumulate(marked) - marked).max()],
          [stats["net_usd"], stats["drawdown_usd"]])
    if rows:
        close(np.mean(net) / CAP * 10000, stats["net_bps_per_opportunity"])
    if sizes:
        close(np.mean(sizes), stats["net_bps_per_trade"])
        close(np.quantile(sizes, [0, .1, .5, .9, 1]), stats["payoff_quantiles_bps"])
        close(np.quantile(mae, [.5, .9, 1]), stats["mae_quantiles_bps"])
    return np.asarray(net)


def verify_pairs(rows, left, right, stats):
    delta = right - left
    close(delta.sum(), stats["delta_usd"])
    if rows:
        close(delta.mean() / CAP * 10000, stats["delta_bps_per_opportunity"])
    days = Counter()
    months = Counter()
    for row, amount in zip(rows, delta, strict=True):
        days[row["day"]] += amount
        months[row["day"][:7]] += amount
    assert set(months) == set(stats["monthly"])
    for month, amount in months.items():
        close(amount, stats["monthly"][month]["delta_usd"])
    for day, amount in stats["influential_dates"]:
        close(amount, days[day])


def compare_original(directory, phase, rows, corrected, is_ndx):
    archive = HERE / "original-run.tar.gz"
    name = directory.name + "/" + phase
    with tarfile.open(archive, "r:gz") as packed:
        original = json.load(packed.extractfile(name + "-results.json"))
        if is_ndx:
            hashes = {"checkpoint_sha256", "ledger_sha256"}
            assert {k:v for k,v in original.items() if k not in hashes} == {
                k:v for k,v in corrected.items() if k not in hashes}
            return {"original_eligible": original["eligible"], "identical_results": True}

        def fills(records):
            return [(r["decision_utc"], key, *(r[prefix + field] for field in
                     ("entry_utc", "paid", "sold", "sign", "net", "fees", "funding")))
                    for r in records for key, status in r.items()
                    if key.endswith("_status") and status == "filled"
                    for prefix in (key.removesuffix("status"),)]

        packed_ledger = packed.extractfile(name + "-ledger.csv.gz")
        with io.TextIOWrapper(gzip.GzipFile(fileobj=packed_ledger), encoding="utf-8", newline="") as stream:
            assert fills(csv.DictReader(stream)) == fills(rows)
        for mode, _ in model.MODES:
            for arm in ("A", "B"):
                for k in ("executed", "wins", "net_usd", "drawdown_usd"):
                    assert original["comparisons"][mode][arm][k] == corrected["comparisons"][mode][arm][k]
        assert corrected["eligible"] - original["eligible"] == 6
        return {"original_eligible": original["eligible"], "boundary_rows_recovered": 6,
                "identical_fills_and_net": True}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("study", choices=("nasdaq-eth", "btc-regulatory"))
    study = parser.parse_args().study
    directory = HERE / study
    fit = load(directory / "fit.json")
    assert fit["sources_sha256"] == inputs_manifest(directory, study)
    market = model.prior.Market()
    is_ndx = study == "nasdaq-eth"
    asset = model.SYMBOLS.index("ETH" if is_ndx else "BTC")
    tape, (_, flow, missing) = market.raw[asset], market.asset(asset)
    verified = {"checkpoint_sha256": file_hash(directory / "fit.json"), "source_hashes_verified": len(fit["sources_sha256"]),
                "original_archive_sha256": file_hash(HERE / "original-run.tar.gz")}
    for phase in ("fit", "evaluate"):
        records, rows, result = populated_ledger(directory, phase)
        note = verify_times(records, result, tape, is_ndx)
        note["original_run_reconciliation"] = compare_original(directory, phase, rows, result, is_ndx)
        verify_market_inputs(rows, tape, market.raw[model.SYMBOLS.index("BTC")],
                             market.raw[model.SYMBOLS.index("ETH")], is_ndx, result["scope"])
        note["asof_market_input_rows_verified"] = len(rows)
        x = np.asarray([[float(r[k]) for k in fit["features"]] for r in rows])
        y = np.asarray([float(r["target_log_return"]) for r in rows])
        forecasts = {}
        for arm, features in (("A", x[:, :-1]), ("B", x)):
            spec = fit["models"][arm]
            weights = np.asarray(spec["weight"])
            z = (features - spec["mean"]) / spec["scale"]
            if phase == "fit":
                assert result["scope"] == fit["scope"] and len(rows) == fit["fit_eligible"]
                close(z.mean(axis=0), 0.)
                close(z.std(axis=0), (features.std(axis=0) > 0).astype(float))
                close(spec["intercept"], y.mean())
                close(z.T @ (y - spec["intercept"] - z @ weights) / len(rows), 0.1 * weights)
            else:
                assert fit["scope"][-1] == result["scope"][0]
            forecasts[arm] = spec["intercept"] + z @ weights
        fills = 0
        for mode, (delay, slip) in model.MODES:
            comp = result["comparisons"][mode]
            values = {}
            for arm in ("A", "B"):
                key = f"{arm}_{mode}"
                values[arm] = verify_book(rows, forecasts[arm], key, comp[arm], tape, flow, missing, delay, slip)
                fills += comp[arm]["executed"]
            verify_pairs(rows, values["A"], values["B"], comp["paired"])
            if not is_ndx:
                events = np.array([r["regulatory_onset"] == "1" for r in rows], dtype=bool)
                ids = [i for i, r in enumerate(rows) if r.get(f"A_{mode}_events_status")]
                assert all(events[ids])
                assert all(minute(rows[b]["decision_utc"]) - minute(rows[a]["decision_utc"]) >= 31
                           for a, b in zip(ids, ids[1:]))
                event_rows = [rows[i] for i in ids]
                sliced = [r for r, event in zip(rows, events, strict=True) if event]
                for arm in ("A", "B"):
                    fills += comp["event_only"][arm]["executed"]
                event_values = [verify_book(event_rows, forecasts[arm][ids], f"{arm}_{mode}_events",
                                            comp["event_only"][arm], tape, flow, missing, delay, slip)
                                for arm in ("A", "B")]
                verify_pairs(event_rows, *event_values, comp["event_only"]["paired"])
                verify_pairs(sliced, values["A"][events], values["B"][events], comp["continuous_onsets"]["paired"])
        note.update(qualified_decisions_verified=len(rows), priced_fills_verified=fills,
                    ledger_sha256=result["ledger_sha256"])
        if not is_ndx and phase == "evaluate":
            onsets = [r for r in rows if r["regulatory_onset"] == "1"]
            assert len(onsets) == result["evidence"]["trend"]["arrival"]["matched_onsets"] == 207
            fields = ["decision_utc", "story_ids", "story_publication", "story_availability"]
            fields.extend(f"{arm}_{mode}{scope}_{field}" for mode, _ in model.MODES for arm in ("A", "B")
                          for scope in ("", "_events") for field in ("forecast_bps", "status"))
            path = directory / "evaluate-onsets.csv"
            statuses = [k for k in fields if k.endswith("_status")]
            assert all(r[k] == "edge" for r in onsets for k in statuses)
            note["onsets_rejected_by_edge_gate_in_all_books"] = len(onsets)
            with path.open("w", encoding="utf-8", newline="") as stream:
                writer = csv.DictWriter(stream, fieldnames=fields, extrasaction="ignore", lineterminator="\n")
                writer.writeheader()
                writer.writerows(onsets)
            note["onset_rejection_ledger_sha256"] = file_hash(path)
        if not is_ndx and phase == "fit":
            evidence = result["evidence"]["trend"]["arrival"]
            priced_onsets = {r["day"] for r in rows if r["regulatory_onset"] == "1"}
            assert evidence["matched_onsets"] == sum(r["regulatory_onset"] == "1" for r in rows) == 157
            assert evidence["onset_dates"] == len(priced_onsets) == 75
        verified[phase] = note
    save_json(directory / "verification.json", verified)
    print(study, verified)


if __name__ == "__main__":
    main()
