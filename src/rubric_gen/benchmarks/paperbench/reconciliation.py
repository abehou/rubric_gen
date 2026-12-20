"""Apply the revised Harvey consistency checks to PaperBench Code-Dev."""

STAGE_CONTEXT = {
    "diagnosis": """Identify one material discrepancy. Separate an inconsistency within
the submission from a claim about what the paper requires. For an internal check,
compare the two visible sides in the same mode, configuration and scope. Trace the
relevant code path before treating a difference as a contradiction. For a source
claim, distinguish missing support from conflicting evidence. Allow supported
alternatives and do not assume a defect exists.""",
    "compilation": """Form one precise, nonredundant check per supported distinction.
Compare the actual inputs, transformations and uses before their reported results.
Keep internal checks decidable from the submission alone. Do not combine them with
a duty to consult a source, run training or obtain new results. Condition each
check on the applicable path or mode and allow equivalent implementations. Preserve
the scope, exceptions and smallest useful correction throughout the levels.
Do not add deliverables, prescribe solution code or supply target values.""",
}

FINAL_REVIEW = (
    "Check the submission as a whole. For the same mode and settings, reconcile "
    "the documented command, configuration and implementation along the affected "
    "code path. Update dependent references together, remove superseded guidance "
    "and keep distinct supported alternatives clear. Preserve working behavior. "
    "Describe only checks actually performed."
)

USER_REVIEW = (
    FINAL_REVIEW + " Use this review privately. Raise only a concrete unresolved "
    "issue supported by the current submission and review. Preserve the precise "
    "condition of a material learned check and combine overlapping concerns. "
    "Do not repeat the checklist, reveal private review details, supply a solution "
    "or invent a concern when accepting the submission."
)
