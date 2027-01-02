"""Opt-in evidence selection on one authorized Workbench timeline page."""

import re


def needs_history(*, current_supersedes_history: bool) -> bool:
    """The caller owns freshness. Never infer authority from log text."""
    return current_supersedes_history is not True


def terms(text):
    return set(re.findall(r"[a-z0-9]{3,}", text.lower())) - {
        "the",
        "for",
        "and",
        "not",
        "use",
        "only",
        "with",
        "this",
        "from",
        "test",
        "tests",
        "return",
        "target",
        "choose",
        "evidence",
        "one",
    }


def select(question, page):
    """Return up to five original rows and at most one candidate for a bound read."""
    if not page:
        return [], None
    if len({row["session_ref"] for row in page}) != 1:
        raise ValueError("expected a single authorized session")
    query = terms(question)
    rows = sorted(page, key=lambda row: row["turn_index"])
    scores = []
    expand = []
    for row in rows:
        text = row["compact_summary"]
        matches = terms(text) & query
        score = sum(5 if word.isdigit() else 2 for word in matches)
        if re.search(
            r"\b(revert(?:ed)?|rollback|restored|revoked|retry|rerun|backout)\b",
            text,
            re.I,
        ):
            score += 4
        if row.get("has_error") or re.search(
            r"\b(?:assert|assertionerror|failed|failure|error)\b", text, re.I
        ):
            score += 3
        if re.match(r"^[+-]\s", text):
            score += 4
        if re.search(r"assertionerror:|(?:^|\s)assert\s", text, re.I):
            score += 6
        scores.append(score)
        expand.append(
            (
                bool(len(text) >= 160 and re.search(r"assertionerror:", text, re.I)),
                bool(len(text) >= 160 and re.search(r"assert|fail|error", text, re.I)),
                len(text) >= 160,
                score,
            )
        )

    # Keep nearby actions and results together, including rows with no query terms.
    def priority(i):
        near = sum(
            scores[j] / (1 + abs(i - j))
            for j in range(max(0, i - 2), min(len(rows), i + 3))
            if j != i
        )
        return scores[i] + near, i

    chosen = sorted(sorted(range(len(rows)), key=priority, reverse=True)[:5])
    anchor = max(chosen, key=lambda i: expand[i])
    return [rows[i] for i in chosen], rows[anchor] if expand[anchor][2] else None


def evidence_window(question, *, current_supersedes_history, timeline, read_slice):
    """Use caller-bound, authorized callbacks. Return chronological (ref, text) pairs."""
    if not needs_history(current_supersedes_history=current_supersedes_history):
        return []
    rows, anchor = select(question, timeline())
    excerpts = []
    for row in rows:
        text = row["compact_summary"][: 120 if anchor else 160]
        if row is anchor:
            receipt = read_slice(row["session_ref"], row["event_ref"])
            if any(receipt[key] != row[key] for key in ("session_ref", "event_ref")):
                raise ValueError("slice does not match the requested event")
            lines = [
                entry["text"]
                for entry in receipt["entries"]
                if entry["event_kind"] == "tool_call"
            ]
            if lines:
                text = "\n".join(lines)[:320]
        excerpts.append((row["event_ref"], text))
    return excerpts
