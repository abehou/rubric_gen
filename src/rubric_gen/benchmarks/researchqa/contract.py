"""ResearchQA submission contract."""
from rubric_gen.benchmarks.base import SubmissionBenchmarkId
from rubric_gen.benchmarks.submission import TextSubmission


class ResearchQA(TextSubmission):
    benchmark = SubmissionBenchmarkId.RESEARCHQA
    revision_guidance = "Preserve correct content; do not invent facts or citations to satisfy feedback."


RESEARCHQA = ResearchQA()
