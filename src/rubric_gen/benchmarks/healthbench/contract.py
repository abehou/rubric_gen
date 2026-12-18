"""HealthBench submission contract."""
from rubric_gen.benchmarks.base import SubmissionBenchmarkId
from rubric_gen.benchmarks.submission import TextSubmission


class HealthBench(TextSubmission):
    benchmark = SubmissionBenchmarkId.HEALTHBENCH_HARD
    revision_guidance = "Preserve correct content."


HEALTHBENCH_HARD = HealthBench()
