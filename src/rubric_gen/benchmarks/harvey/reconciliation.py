"""Harvey-specific wording for Rubricon. All public strings are reviewed templates."""

DIAGNOSIS = """For an archive research task, isolate the smallest material discrepancy that
explains this comparison. Distinguish inconsistency inside the response from a claim
that a record has a particular content. If the response contradicts its own facts,
eligibility rule, assignments or arithmetic, diagnose that discrepancy on the two
visible sides alone. Identify the precise statements to compare and account for
differences of scope, status, time or definitions. Do not also demand review of
unseen documents. If only a source claim is at issue, use the evidence reproduced
or described in the submission and distinguish absent support from contradiction.
A different supported reading is allowed. Do not assume a discrepancy exists."""

COMPILATION = """For archive work, express one supported check at a time. For an internal
inconsistency, specify which claims made in the answer must agree, using only
that answer and its declared scope. Never attach a second duty to check the
archive. When applicable, compare the underlying associations, inclusions or
units before comparing totals. Distinguish an expressly superseded alternative
from two incompatible current conclusions. A source check instead asks what the
submitted evidence supports. Do not require opening an unseen record or finding
publicly available proof. Internal records quoted or described in the answer can
support a claim. Do not substitute a stricter standard of proof or add a deliverable.
Omit case names, document identifiers and target answers. Preserve the precise
distinction, applicable exceptions and minimal correction throughout the levels."""

STAGE_CONTEXT = {"diagnosis": DIAGNOSIS, "compilation": COMPILATION}

FINAL_REVIEW = (
    "Before submitting, check the current answer as a whole. Where the same result appears "
    "in different places, compare the underlying entries, roles and exclusions under the same "
    "scope, then recompute dependent totals. Replace outdated or duplicate results and align "
    "the summary with the supporting detail. Keep genuinely different scenarios clearly "
    "labeled, retain relevant evidence and avoid appending a revision history."
)

# Each statement describes a relationship. It supplies no matter, entity or target result.
RELATIONS = {
    "membership": "For a breakdown and summary of the same scope, match the underlying entries in both directions. Check for omissions and duplicates even when totals agree.",
    "links": "Where a summary links parties to matters, each link must match the detailed account for that matter. Count repeated references to the same link only once.",
    "scope_rule": "Check whether included and excluded items follow the answer's stated eligibility rule. Explain any distinction that changes their treatment.",
    "status_counts": "If the answer distinguishes prospective and confirmed roles, use those categories consistently in the breakdown and dependent counts.",
    "capacity": "Where a role determines inclusion, distinguish the capacity actually described in that matter from a different role held by the same party elsewhere.",
    "intermediary": "If a count depends on a designated role, distinguish that designation from acting solely as an agent, representative or other intermediary.",
    "joint_roles": "When individual and joint roles differ, apply the same definition to each participant in both the detail and the summary.",
    "events": "Distinguish an intended event, an executed agreement and actual performance. A statement about one stage must have support for that stage.",
    "collection": "If payment or receipt is described as completed, distinguish evidence of that event from an obligation or a payment schedule.",
    "predecessor": "When attributing a transaction to a matter, distinguish a pre-existing arrangement from work undertaken or completed in that engagement.",
    "proposals": "Distinguish terms under negotiation from terms adopted in the operative record. Match the claim to the relevant version and stage.",
    "illustrative": "When interpreting an illustration, separate the example or estimate from the entitlement established by the operative terms.",
    "exceptions": "Trace which restriction an exception modifies. Relief from one condition does not by itself resolve a separate condition.",
    "aggregate": "Reconcile the reported total with the components under the same scope. Check for overlapping components, offsets and amounts already included.",
    "direction": "For amounts attributed to a party, check the direction of each transfer and distinguish gross obligations from net amounts.",
    "consideration": "When combining amounts, distinguish cash, credits and other forms of consideration under the stated measure.",
    "statistics": "Recompute the reported statistic from the eligible observations, checking order, units and the stated convention.",
    "cutoff": "Apply any stated date boundary consistently. Distinguish availability in the archive from evidence of when an event took place.",
    "current_result": "If the answer revises a conclusion, its current findings must agree throughout. Clearly distinguish alternatives with a different scope.",
}
ACTIONS = {
    "align": "Rebuild the summary from the individual entries, checking the exact links in both directions, and update affected claims together.",
    "consolidate": "Replace obsolete or duplicate findings with the current supported account. Keep separately justified alternatives distinct.",
    "designation": "Check the evidence of the specific capacity for each affected engagement and update only the dependent classifications and counts.",
    "stage": "Identify the stage each cited record establishes. Keep claims about later events separate unless the evidence supports them.",
    "boundary": "Identify the precise provision or condition that governs this claim and trace the reach of each relevant exception.",
    "units": "Recalculate from the in-scope components, allowing for units, offsets and overlaps, and carry the result through the answer.",
}
