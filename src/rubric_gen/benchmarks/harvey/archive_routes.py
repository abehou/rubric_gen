"""Evidence leads for the additional Firm Knowledge tasks. Positions are ordinal."""
from pathlib import Path
import re
from .targeted import references, check_message


def _leads():
    lines = Path(__file__).with_name("leads.txt").read_text().splitlines()
    return {task: tips for task, *tips in (line.split("|") for line in lines)}


LEADS = _leads()
# Group-level or exception references in these tests are not failed matter labels.
SUMMARY = {"016": {12}, "084": {1}, "100": {1, *range(14,19)}, "119": {23},
           "142": {25}, "144": set(range(23,29)), "188": set(range(1,29)),
           "210": set(range(1,15)), "062": {9}}


def extend(public, row):
    """Keep ordered requirements independent of statuses and document lookups."""
    lines = Path(__file__).with_name("dimensions.txt").read_text().splitlines()
    for line in lines:
        if not line or line.startswith("#"):
            continue
        if line.startswith("["):
            task, index = line[1:-1].split()
            if task in public:
                raise ValueError(f"Duplicate task {task}")
            scope = {
                "119": "Does not count out-of-scope matters as settlements or judgments.",
                "210": "Does not include out-of-scope clients in the top group.",
            }.get(task, "Does not include out-of-scope matters in the reported population.")
            tips = LEADS[task]
            public[task] = [row("Scope precision", scope, [int(index)], tips[0], tips[1], direct=True)]
            continue
        positions, name, requirement = line.split("|")
        indices = []
        for part in positions.split(","):
            bounds = list(map(int, part.split("-")))
            indices.extend(range(bounds[0], bounds[-1]+1))
        focus = _focus(name)
        public[task].insert(-1, row(name, requirement, sorted(set(indices)), tips[focus], tips[(focus+1)%3]))


def _focus(name):
    if re.search("counts?|distribution|annual|mix|average|attribution|rate|breakdown|shares|trend|frequency|rank|cutoff",name,re.I):
        return 2
    if re.search("coverage|population|scope|year|filing|signing|intake|status", name, re.I):
        return 0
    return 1


def diagnose(task, draft, rubric, criteria, checks, previous, spec):
    rows = re.findall(r"^\[A\]: (.*)$", rubric, re.M)
    if len(rows) != len(criteria):
        raise ValueError("Expected the selected binary Harvey wording")
    seen = references(draft)
    failed = {i for i in range(1, len(rows)+1) if not criteria[f"criterion_{i}"]["points"]}
    tips = LEADS[task]
    claimed = set()
    for rule in spec:
        name = rule["name"]
        check = checks[name]
        if check["status"] == "met":
            continue
        positions = failed.intersection(rule["sources"])
        # The first relevant unmet dimension gets the pointer. A composite
        # failure never implies that every subdimension for this ID failed.
        pointers = set()
        unseen = False
        for pos in sorted(positions):
            if pos in SUMMARY.get(task, ()):
                continue
            targets = references(rows[pos-1]).keys()
            if rule["direct"]:
                mark = criteria[f"criterion_{pos}"]
                cited = references(mark.get("judge_reason", mark.get("reason", "")))
                targets = cited.keys() - targets
            elif len(targets) != 1:
                continue
            pointers.update(seen[i] for i in targets if i in seen)
            unseen |= bool(targets - seen.keys()) and not rule["direct"]
        streak = 0
        for past in reversed(previous):
            if not positions.intersection(past):
                break
            streak += 1
        regression = previous and positions.difference(previous[-1])
        signals = []
        if regression:
            signals.append("Recheck the latest edits and preserve previously supported findings.")
        elif streak:
            signals.append("This issue persists. Reconcile the sources before revising.")
        elif previous and check["feedback"].startswith("Improved."):
            signals.append("Preserve the supported changes.")
        if rule["direct"]:
            signals.append("Check the inclusion basis for the reported population against the request.")
        if pointers - claimed:
            signals.append("Verify the evidence for " + ", ".join(sorted(pointers - claimed)) + ".")
            claimed.update(pointers)
        if unseen and re.search("coverage|population|evidence|identification|scope|documents|docket", name, re.I):
            signals.append("Check for gaps beyond the entries already discussed.")
        tip = tips[(_focus(name) + min(streak,2))%3]
        check["feedback"] = " ".join([*signals, tip])
        check_message(check["feedback"],draft)
