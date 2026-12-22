"""Offline Windows review rule. Ground truth is assigned, never inferred from idleness."""
from dataclasses import replace

from zen.diagnostics import helper_key, review_helpers
from zen.trees import Node, Snapshot


def replay():
    helper = Node(700001, 700000, "python.exe", 50, 1, 40 << 20, io=(20, 10))
    cases = [
        # Label, abandoned by construction, observed, change, same user, protection, parent listed
        ("abandoned agent helper", True, True, {}, True, set(), False),
        ("abandoned but never recorded", True, False, {}, True, set(), False),
        ("intentional detached server", False, True, {}, True, set(), False),
        ("idle worker with parent", False, True, {}, True, set(), True),
        ("unidentified owner", False, True, {}, False, set(), False),
        ("protected worker", False, True, {}, True, {"python"}, False),
        ("CPU active", False, True, {"cpu": 1.5}, True, set(), False),
        ("writing", False, True, {"io": (20, 28)}, True, set(), False),
        ("missing I/O", False, True, {"io": None}, True, set(), False),
        ("reused PID", False, True, {"birth": 51}, True, set(), False),
        ("unrelated quiet worker", False, False, {}, True, set(), False),
        ("database", False, True, {"name": "postgres.exe"}, True, set(), False),
    ]
    for label, abandoned, recorded, change, owner, protected, listed in cases:
        current = replace(helper, **change)
        prior = replace(helper, name=current.name, birth=current.birth)
        ids = {helper.pid, helper.parent} if listed else {helper.pid}
        before = Snapshot({helper.pid: prior}, ids, 1)
        after = Snapshot({current.pid: current}, ids, 1.25)
        known = {helper_key(helper)} if recorded else set()
        hits = review_helpers(before, after, known, protected, lambda _: owner)
        yield dict(label=label, abandoned=abandoned, review=bool(hits))


if __name__ == "__main__":
    import json
    print(json.dumps(list(replay()), indent=2))
