"""Evaluate an original proposal's registered entry conditions using historical receipts."""
import hashlib
import math
import operator


OPERATORS = {"gt": operator.gt, "ge": operator.ge, "lt": operator.lt, "le": operator.le,
             "eq": operator.eq}


def text_digest(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def number(value):
    return type(value) in (float, int) and math.isfinite(value)


def test_predicate(check, evidence, clock):
    sample = evidence.get(check["field"])
    if not sample or not sample.get("source_id"):
        return None
    event, receipt = sample.get("event_ms"), sample.get("receipt_ms")
    age = check["max_age_ms"]
    if type(age) is not int or age < 0:
        raise ValueError("Invalid predicate freshness limit")
    if type(event) is not int or type(receipt) is not int or not clock-age <= event <= receipt <= clock:
        return None
    op, target, reading = check["op"], check["value"], sample.get("value")
    if op not in OPERATORS:
        raise ValueError("Unsupported registered entry predicate")
    if type(target) is bool and op == "eq":
        return reading == target if type(reading) is bool else None
    if not number(target):
        raise ValueError("Invalid registered predicate threshold")
    return OPERATORS[op](reading, target) if number(reading) else None


def condition_at_entry(idea, replay, delay_seconds):
    text = idea.get("entry_condition")
    rule = idea.get("entry_rule") or {}
    decision = idea.get("decision_ms")
    sealed = rule.get("frozen_ms")
    if (not isinstance(text, str) or not text.strip() or type(decision) is not int or
            type(sealed) is not int or sealed > decision or rule.get("complete") is not True or
            rule.get("text_sha256") != text_digest(text) or not rule.get("checks")):
        return "unresolved"

    # A failure of any necessary condition suffices. Success requires all receipts.
    outcomes = []
    for check in rule["checks"]:
        phase = check["at"]
        if phase == "decision":
            observations = idea.get("decision_observations", {})
            clock = decision
        elif phase == "entry":
            observations = replay.get("entry_observations", {})
            clock = decision + delay_seconds * 1000
        else:
            raise ValueError("Entry predicate phase must be decision or entry")
        outcomes.append(test_predicate(check, observations, clock))
    if False in outcomes:
        return "failed"
    return "unresolved" if None in outcomes else "met"
