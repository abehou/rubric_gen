"""Explicit registry for submission-revision benchmarks."""

from __future__ import annotations

from rubric_gen.benchmarks.base import SubmissionBenchmark, SubmissionBenchmarkId
from rubric_gen.benchmarks.harvey.contract import FIRM_KNOWLEDGE
from rubric_gen.benchmarks.biomnibench.contract import BIOMNIBENCH_DA
from rubric_gen.benchmarks.paperbench.contract import PAPERBENCH_CODE_DEV
from rubric_gen.benchmarks.healthbench.contract import HEALTHBENCH_HARD
from rubric_gen.benchmarks.researchqa.contract import RESEARCHQA


_SUBMISSION_BENCHMARKS: dict[SubmissionBenchmarkId, SubmissionBenchmark] = {
    SubmissionBenchmarkId.BIOMNIBENCH_DA: BIOMNIBENCH_DA,
    SubmissionBenchmarkId.HARVEY_FIRM_KNOWLEDGE: FIRM_KNOWLEDGE,
    SubmissionBenchmarkId.PAPERBENCH_CODE_DEV: PAPERBENCH_CODE_DEV,
    SubmissionBenchmarkId.HEALTHBENCH_HARD: HEALTHBENCH_HARD,
    SubmissionBenchmarkId.RESEARCHQA: RESEARCHQA,
}


def get_submission_benchmark(
    benchmark: SubmissionBenchmarkId | str,
) -> SubmissionBenchmark:
    """Return the native contract for one submission benchmark."""

    return _SUBMISSION_BENCHMARKS[SubmissionBenchmarkId(benchmark)]
