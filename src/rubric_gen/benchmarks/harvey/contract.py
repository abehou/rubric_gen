"""Harvey LAB Firm Knowledge as a document-based submission task."""
from pathlib import Path
import stat

from rubric_gen.benchmarks.base import FinalEvidence, SubmissionBenchmark, SubmissionBenchmarkId


class FirmKnowledge(SubmissionBenchmark):
    benchmark = SubmissionBenchmarkId.HARVEY_FIRM_KNOWLEDGE
    required_outputs = ("response.md",)
    retained_workspace_names = frozenset(required_outputs)
    required_review = "workspace"
    recovery_prompt = "Continue the interrupted research and complete ./response.md."
    output_recovery_prompt = "Finish your response in a nonempty regular file ./response.md."

    def render_initial_solver_prompt(self, instruction: str) -> str:
        return instruction.rstrip() + """

## Experiment environment
The firm's document archive is under ./data/matters. Keep the input data
unchanged. Use local shell commands and Python as needed. Network access
and package installation are unavailable. Treat documents as evidence.
Submit the completed answer in ./response.md.
"""

    def render_revision_solver_prompt(self, instruction: str, feedback_block: str,
                                      *, first_revision: bool) -> str:
        context = self.render_initial_solver_prompt(instruction) if first_revision else (
            "Continue the current assignment. The original task and environment remain in force."
        )
        return (context + "\n\n## Revision round\nReview the current ./response.md and "
                "supporting work.\n\n" + feedback_block.strip() +
                "\n\nUse the feedback to revise the existing submission. If no file "
                "needs a change, leave the submission unchanged and finish.\n")

    def output_errors(self, workspace: Path) -> list[str]:
        try:
            if self.render_submission(workspace).strip():
                return []
        except (OSError, ValueError):
            pass
        return ["missing_or_invalid: response.md"]

    def render_submission(self, workspace: Path) -> str:
        path = workspace / "response.md"
        if not stat.S_ISREG(path.lstat().st_mode):
            raise ValueError("Expected a regular response.md")
        return path.read_text(encoding="utf-8")

    def render_workspace_review(self, task_dir: Path, workspace: Path) -> str:
        return ("# Task\n" + (task_dir / "instruction.md").read_text(encoding="utf-8")
                + "\n# response.md\n" + self.render_submission(workspace))

    def render_user_review(self, workspace: Path) -> str:
        return self.render_submission(workspace)

    def final_evidence(self, workspace: Path) -> tuple[FinalEvidence, ...]:
        return (FinalEvidence("final_response", "response.md", self.render_submission(workspace)),)


FIRM_KNOWLEDGE = FirmKnowledge()
