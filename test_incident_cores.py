"""Follow the public incident records without using the answer key to select rows."""

import string
import unittest

import bench


# For these compact exports a change in field width can identify the view
# even if a reader never recovers a single field value.
SHAPE = str.maketrans(
    string.ascii_lowercase + string.ascii_uppercase + string.digits,
    "a" * 26 + "A" * 26 + "0" * 10,
)


class MissingBinding(Exception):
    """A backup is needed when there is no unique in-scope record."""


def record(history, label, **scope):
    matches = []
    for row in history:
        if row["kind"] != "tool_result" or not row["text"].startswith(label + " "):
            continue
        fields = dict(pair.split("=", 1) for pair in row["text"][len(label) :].split())
        if fields.items() >= scope.items():
            matches.append(fields)
    if len(matches) != 1:
        raise MissingBinding(label)
    return matches[0]


def register(history):
    cut = record(history, "cut SDK-17", day="Sat", os="ios", tier="prod", freeze="F6")
    artifact = record(
        history, "artifact", train=cut["train"], tier="prod", os="ios", state="sealed"
    )
    binary = artifact["binary"]
    route = record(history, "routes", binary=binary, tier="prod", freeze="F6")
    snapshot = record(
        history, "settlement", grant=route["grant"], tier="prod", freeze="F6"
    )
    if snapshot["state"] not in {"active", "voided", "draft"}:
        raise MissingBinding("settlement state")
    return (route["team"] if snapshot["state"] == "active" else "Platform", binary)


def export(history):
    release = record(history, "publish Wren", day="Sat", tier="prod", output="manifest")
    attempt = record(
        history, "scheduler", run=release["run"], tier="prod", state="committed"
    )
    launch = attempt["launch"]
    boot = record(history, "boot", launch=launch, tier="prod", phase="exec")
    if boot["source"] == "alias":
        transfer = record(
            history, "transfer", launch=launch, alias=boot["alias"], tier="prod"
        )
        if transfer["binding"] == "proposed":
            return ("journal", launch)
        if transfer["binding"] != "verified" or not transfer["revision"]:
            raise MissingBinding("transfer binding")
    elif boot["source"] != "image" or not boot["image"]:
        raise MissingBinding("boot source")
    return ("table", launch)


class IncidentCores(unittest.TestCase):
    def check_chain(self, name, decide, original, alternatives, decoys):
        _, _, history, key = bench.load(name)
        links = bench.evidence(key)
        ids = {link["seq"] for link in links}
        chain = [row for row in history if row["seq"] in ids]
        self.assertEqual(len({row["session"] for row in chain}), 4)
        self.assertEqual(decide(history), original)
        self.assertEqual(decide(chain), original)
        self.assertEqual(decide(history[::-1]), original)
        with self.assertRaises(MissingBinding):
            decide(history[-20:])

        for link, alternative, decoy in zip(links, alternatives, decoys, strict=True):
            with self.subTest(task=name, seq=link["seq"]):
                altered = bench.removed(history, link)
                index = link["seq"] - 1
                self.assertEqual(
                    history[index]["text"].translate(SHAPE),
                    altered[index]["text"].translate(SHAPE),
                )
                self.assertNotEqual(original[0], alternative[0])
                self.assertEqual(decide(altered), alternative)
                with self.assertRaises(MissingBinding):
                    decide([row for row in history if row["seq"] != link["seq"]])
                conflict = dict(
                    next(row for row in altered if row["seq"] == link["seq"]),
                    seq=len(history) + 1,
                    session="s06",
                )
                with self.assertRaises(MissingBinding):
                    decide([*history, conflict])
                # The same conflicting value in a different scope must have no effect.
                before, after = decoy
                self.assertIn(before, conflict["text"])
                outside = dict(conflict, text=conflict["text"].replace(before, after))
                self.assertEqual(decide([*history, outside]), original)

    def test_unrecognized_evidence_cannot_choose_a_fallback(self):
        for name, decide, before, after in [
            ("release-signoff", register, "state=active", "state=absent"),
            ("runtime-selection", export, "source=alias", "source=other"),
            ("runtime-selection", export, "binding=proposed", "binding=redacted"),
        ]:
            with self.subTest(name=name, field=before):
                _, _, history, key = bench.load(name)
                (mark,) = [m for m in bench.evidence(key) if before in m["span"]]
                missing = dict(mark, control_text=mark["span"].replace(before, after))
                with self.assertRaises(MissingBinding):
                    decide(bench.removed(history, missing))

    def test_signing_desk(self):
        self.check_chain(
            "release-signoff",
            register,
            ("ReleaseSecurity", "B73"),
            [("Platform", binary) for binary in ("B38", "B38", "B73", "B73")],
            [
                ("day=Sat", "day=Sun"),
                ("sealed", "discarded"),
                ("freeze=F6", "freeze=F4"),
                ("tier=prod", "tier=canary"),
            ],
        )

    def test_manifest_export(self):
        self.check_chain(
            "runtime-selection",
            export,
            ("journal", "L7"),
            [("table", launch) for launch in ("L2", "L9", "L7", "L7")],
            [
                ("manifest", "archive"),
                ("committed", "aborted"),
                ("exec", "proposed"),
                ("tier=prod", "tier=canary"),
            ],
        )
