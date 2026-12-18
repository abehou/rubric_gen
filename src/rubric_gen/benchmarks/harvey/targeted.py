"""Private, pilot-specific routing. Only reviewed prose and current draft IDs are rendered."""
from collections import defaultdict
import re

MATTER = re.compile(r"(?<!\d)\d{4}[-‐‑‒–—−]\d{5}(?!\d)")
def references(text):
    return {m[:4] + "-" + m[-5:]: m for m in MATTER.findall(text)}

def check_message(text, draft):
    if references(text).keys() - references(draft).keys():
        raise ValueError("Only use an intact matter ID from the current response.")
    if re.search(r"\d|[$%£€]|\.(?:eml|docx?|xlsx?|pptx?|pdf)\b|criterion_\d|judge_reason|rubric_text",
                 MATTER.sub("", text), re.I):
        raise ValueError("Use prose and existing matter IDs only. Do not quote numbers even from the draft. "
                         "Omit ALL section or clause numbers, counts, rates, fractions, amounts, dates, filenames and scoring details. "
                         "Use 'the cited provision', 'the reported total' or 'the stated rate'. Describe what to verify without reciting a value. "
                         "Check every concern. Only the intact matter IDs in the current response may contain digits.")

# These refer to the five reviewed source lists, never to the precision allowlists.
# Entries within a family can pass independently. No source index is shown to a solver.
FAMILIES = {
    "011": [(1,9, "Deal coverage|Matter attribution"), (10,18,"Source identification|Adopted terms")],
    "021": [(1,12,"Facility coverage|Document availability|Matter attribution"),
            (13,23,"Executed facility evidence|Document attribution")],
    "041": [(1,21,"Lead institution identification|Matter attribution|Frequency accuracy|Mandate coverage")],
    "121": [(6,16,"Matter coverage|Individual amounts|Client perspective")],
    "141": [(1,27,"Qualifying matters|Fraud exception|Signed population|Transaction coverage")],
}

# Search leads are deliberately conditional. They do not prescribe an inclusion,
# a classification, a document name, or the value to enter.
LEADS = {
    "011": {
        "population": ("Search negotiated adjustment language inside leverage definitions, including facilities using a different heading for EBITDA.",
                       "Trace borrower comments to the operative wording. A separate negotiation record is optional."),
        "support": ("Check the document choice against the specific adopted adjustments. Cite the operative definition or an accepted supporting record.",
                    "Compare executed definitions with term sheets, closing materials and analysis of adjustments. Identify which source supports the final treatment."),
        "terms": ("Check internal analysis of defined terms and covenant construction alongside the cited agreement.",
                  "Look in transaction analysis materials for the explanation of the EBITDA build. Link the relevant memo to the adopted adjustments."),
        "closing": ("Review the closing team's summary of final negotiated terms alongside the agreement.",
                    "Look in closing materials for a memorandum explaining the adjustments. Reconcile any differences with the signed wording."),
    },
    "021": {
        "population": ("Check the facility and its security separately. Trace whether it was put in place even when the executed instrument cannot be located.",
                       "Compare the matter opening record with closing, security or payoff records. Separate completed financings from proposals."),
        "bridge": ("Revisit bridge and take-out financing files. Distinguish an existing secured facility from the proposed replacement and check availability separately.",
                   "Look for real estate financing work. Compare debt summaries and payoff correspondence to the proposed loan documents before deciding scope."),
        "support": ("Check that the cited instrument is the executed facility itself and belongs to the correct borrower and matter.",
                    "Distinguish the credit, loan or bridge agreement from security documents and closing checklists. Check client attribution even for an abbreviated borrower."),
    },
    "041": {
        "population": ("Trace each lead designation to the exact legal entity and matter before counting. Include mandates that never priced.",
                       "Compare the engagement, proposed offering materials and subsequent status records. Check for a lead role under a different title."),
        "similar": ("Compare the full legal names of similarly named institutions and make the distinction explicit.",
                    "Check for affiliates or lookalikes. Keep distinct institutions separate even if the short names coincide."),
        "placement": ("Check placement arrangements for evidence of whether any intermediary served. Distinguish a missing record from express absence.",
                      "Read the placement terms and engagement history, including any issuer-direct arrangements."),
        "bank": ("Check whether the lead bank is named in an unpriced or pending mandate. Verify the scope of the role before relying on pricing status.",
                 "Recheck engagement and transaction planning documents for lead banking roles even if final underwriting documents are unavailable."),
    },
    "121": {
        "population": ("Check the client, final consideration and payer against the release or disposition record.",
                       "Separate concluded resolutions from drafts. Compare each amount with the release and the record of performance."),
        "redeem": ("Check whether a redemption payment forms consideration for a settlement even when documented separately.",
                   "Trace the cross-references between the release, the purchase of an ownership interest and the conditions for dismissal of the dispute."),
        "mediation": ("Recheck whether pre-suit mediation of a commercial dispute falls within the practice scope. Verify the resolution on its merits.",
                      "Compare the engagement description with the signed resolution. Check whether requiring a filed complaint silently narrows the request."),
    },
    "141": {
        "population": ("Trace fraud language separately through the cap and basket provisions. Check signing independently from the file label.",
                       "Check the definitions, exceptions and cross-referenced claims subject to each limit. Separate missing evidence from a negative finding."),
        "execution": ("Cross-check any draft-only classification against later closing materials for evidence of signing. Verify the provision independently.",
                      "Check dated officer certificates, opinions and transfer documents for references to a definitive agreement. State any remaining uncertainty about its terms."),
        "limits": ("Distinguish the general representation cap from any overall ceiling. Trace which fraud claims fall under each and which thresholds apply.",
                   "Check the reach of exceptions across covered claims, exclusive remedies and indemnification limits. If the documents conflict, report the basis for your interpretation."),
    },
}
SPECIAL = {
    "011": {14:"terms",15:"closing"},
    "021": {9:"bridge"},
    "041": {4:"similar",15:"similar",6:"placement",16:"bank",18:"bank"},
    "121": {7:"redeem",15:"mediation"},
    "141": {15:"execution", **dict.fromkeys((13,16,17,21,22,23,24,26),"limits")},
}

def diagnosis(task, draft, rubric, criteria, checks, previous_failures):
    rows = re.findall(r"^\[A\]: (.*)$", rubric, re.M)
    if len(rows) != len(criteria):
        raise ValueError("Expected the paired binary Harvey pilot wording")
    failed = {i for i in range(1,len(rows)+1) if not criteria[f"criterion_{i}"]["points"]}
    seen = references(draft)
    def unresolved(names):
        return next((n for n in names.split("|") if checks[n]["status"] != "met"), None)
    groups = defaultdict(set)
    unseen = defaultdict(set)
    missing = defaultdict(set)
    def route(name, hint, ids, number):
        if name is None:
            return
        streak = 0
        for past in reversed(previous_failures):
            if number not in past:
                break
            streak += 1
        regressed = bool(previous_failures and number not in previous_failures[-1])
        # Keep a small set of evidence leads together. Never turn an unseen
        # reference into a row label or expose the number of repeated hints.
        key = (name, hint, min(streak, 2), regressed)
        matched = {seen[k] for k in ids if k in seen}
        if matched:
            groups[key].update(matched)
        else:
            missing[name].add((hint, min(streak, 2)))
            unseen[name].update(ids)

    for lo, hi, titles in FAMILIES[task]:
        for i in sorted(failed.intersection(range(lo,hi+1))):
            hint = SPECIAL[task].get(i, "support" if lo in (10,13) else "population")
            name = unresolved(titles)
            if task == "041" and i == 6:
                name = unresolved("Absence of underwriting|Mandate coverage")
            elif task == "041" and i in (4,15):
                name = unresolved("Entity disambiguation") or name
            elif task == "141" and hint == "execution":
                name = unresolved("Signed population") or name
            elif task == "021" and hint == "bridge":
                name = unresolved("Document availability") or name
            route(name, hint, references(rows[i-1]), i)

    extra = len(rows)
    if extra in failed:
        row = criteria[f"criterion_{extra}"]
        reported = references(row.get("judge_reason", row.get("reason", "")))
        extras = reported.keys() & seen.keys() - references(rows[-1]).keys()
        if extras:
            route("Scope precision", "scope", extras, extra)

    deeper = {
        "011": "Look under analysis, closing and correspondence as well as transaction documents. Trace explanatory discussion to the final defined term.",
        "021": "Separate practice assignment from financing purpose, then check the identity of the client against the parties to the instrument.",
        "041": "Check mandates in reverse from the matter inventory to the institution list. Separate evidence of engagement from the eventual pricing outcome.",
        "121": "Read the recitals and release conditions together, including related transactions and pre-filing disputes. Follow the consideration from payer to recipient.",
        "141": "Check exceptions clause by clause, including indirect carve-outs via excluded claims. Do not assume that execution or a fraud reference alone settles the issue.",
    }
    notes = defaultdict(list)
    for (name, hint, streak, regressed), ids in groups.items():
        text = ("Check the basis for including these entries against the engagement scope. Distinguish incidental mentions or related work from qualifying matters."
                if hint == "scope" else LEADS[task][hint][int(streak > 0)])
        prefix = ("Recheck a change affecting " if regressed else
                  "Still unresolved for " if streak else "Revisit ")
        notes[name].append(prefix + ", ".join(sorted(ids)) + ". " + text)
    for name, leads in missing.items():
        tips = list(dict.fromkeys(LEADS[task][h][int(n>0)] for h,n in sorted(leads)))
        gap = "Check for gaps beyond the matters already identified. "
        if name in ("Facility coverage", "Deal coverage") and task in ("011", "021"):
            words = "zero one two three four five six seven eight nine ten eleven twelve".split()
            n = len(unseen[name])
            gap = "This coverage check still lacks " + words[n] + (" matter reference. " if n == 1 else " matter references. ")
        prior = " ".join(notes[name])
        notes[name].append((gap + " ".join(t for t in tips if t not in prior)).strip())

    for name, lines in notes.items():
        check = checks[name]
        check["feedback"] = " ".join(dict.fromkeys(lines))
    if any(key[2] >= 2 for key in groups) or any(n >= 2 for tips in missing.values() for h,n in tips):
        name = next((n for n in notes if n != "Scope precision"), next(iter(notes)))
        checks[name]["feedback"] += " " + deeper[task]
    if task == "121" and checks["Matter coverage"]["status"] != "met":
        for name in ("Count","Mean","Total","Distribution","Directional totals","Directional counts"):
            if checks[name]["status"] != "met":
                checks[name]["feedback"] = "Resolve disputed inclusions first. " + checks[name]["feedback"]
    for check in checks.values():
        check_message(check["feedback"], draft)
