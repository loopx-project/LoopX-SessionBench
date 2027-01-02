"""Post-verification citation diagnostics. Never pass judge data to a solver."""


def _ids(values):
    if (
        not isinstance(values, list)
        or any(type(i) is not int or i < 1 for i in values)
        or len(set(values)) != len(values)
    ):
        raise ValueError("expected unique positive sequence numbers")
    return set(values)


def diagnose_joint(*, checks, reward, expected, required, cited):
    """Explain an existing Native result using predeclared distinguishing IDs.

    The caller binds checks.json, integer reward, key and submission to one trial.
    ID coverage says nothing about reading the underlying text. Only the original
    supporting set is certified; substitutions need independent review.
    """
    if (
        not isinstance(checks, dict)
        or checks.keys() != {"regression", "canary", "evidence"}
        or any(type(v) is not bool for v in checks.values())
    ):
        raise ValueError("expected complete verifier checks")
    if type(reward) is not int or reward != int(all(checks.values())):
        raise ValueError("inconsistent verifier reward")

    gold, critical, actual = map(_ids, (expected, required, cited))
    if not critical or not critical <= gold:
        raise ValueError("required IDs must be a nonempty subset of expected IDs")
    if checks["evidence"] != (actual == gold):
        raise ValueError("citations inconsistent with verifier evidence")

    auxiliary_exact = (actual - critical) == (gold - critical)
    return dict(
        original_reward=reward,
        delivery=checks["regression"] and checks["canary"],
        evidence_exact=checks["evidence"],
        critical_covered=critical <= actual,
        auxiliary_exact=auxiliary_exact,
        auxiliary_sufficient=True if auxiliary_exact else None,
        missing=sorted(gold - actual),
        extra=sorted(actual - gold),
    )
