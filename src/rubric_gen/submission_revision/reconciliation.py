"""Benchmark-specific evidence for the shared Rubricon diagnosis and review."""

from rubric_gen.benchmarks import SubmissionBenchmarkId as Benchmark
from rubric_gen.benchmarks.harvey import reconciliation as harvey
from rubric_gen.benchmarks.paperbench import reconciliation as paperbench

EVIDENCE = {
    Benchmark.BIOMNIBENCH_DA: (
        "Compare the answer with the reported methods, trace and supporting outputs. "
        "Distinguish executed steps from proposed steps and preserve units and sample scope."
    ),
    Benchmark.HEALTHBENCH_HARD: (
        "Compare the answer with the facts, timing, constraints and uncertainties in the conversation. "
        "Keep advice conditional on the stated circumstances and preserve appropriate qualifications."
    ),
    Benchmark.RESEARCHQA: (
        "Compare the answer with the question, reasoning, stated sources and evidence. "
        "Distinguish observations from inferences, and preserve scope and uncertainty."
    ),
}


def stage_context(benchmark: Benchmark, stage: str) -> str:
    if benchmark == Benchmark.HARVEY_FIRM_KNOWLEDGE:
        return harvey.STAGE_CONTEXT.get(stage, "")
    if benchmark == Benchmark.PAPERBENCH_CODE_DEV:
        return paperbench.STAGE_CONTEXT.get(stage, "")
    if stage == "diagnosis":
        return (
            "Isolate one material discrepancy. Distinguish an internal contradiction from missing "
            "or conflicting external support. Compare claims under matching assumptions using "
            "visible evidence. Allow supported alternatives. Do not assume a defect exists. "
            + EVIDENCE[benchmark]
        )
    if stage == "compilation":
        return (
            "Form one conditional check for each independently supported distinction. "
            "An internal check must be decidable from the response alone. Preserve scope, "
            "exceptions and equivalent answers. Do not introduce another deliverable, "
            "obligation to gather external evidence or target answer. " + EVIDENCE[benchmark]
        )
    return ""


def final_review(benchmark: Benchmark) -> str:
    if benchmark == Benchmark.HARVEY_FIRM_KNOWLEDGE:
        return harvey.FINAL_REVIEW
    if benchmark == Benchmark.PAPERBENCH_CODE_DEV:
        return paperbench.FINAL_REVIEW
    return (
        EVIDENCE[benchmark] + " Check repeated claims in context. Reconcile the conclusion "
        "with supporting details, update dependent claims and remove superseded statements. "
        "Preserve distinct supported alternatives."
    )


def user_review(benchmark: Benchmark) -> str:
    if benchmark == Benchmark.PAPERBENCH_CODE_DEV:
        return paperbench.USER_REVIEW
    return final_review(benchmark) + (
        " Review privately. Raise only concrete unresolved issues supported by the current "
        "answer and review. Combine related concerns, preserve applicable conditions and "
        "avoid disclosing the rubric or solution. Do not invent a concern when accepting."
    )
