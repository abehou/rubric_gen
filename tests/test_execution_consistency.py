import json
from pathlib import Path
from types import SimpleNamespace

from rubric_gen.artifacts.hashing import sha256_text

from rubric_gen.submission_revision.execution_verified_consistency_prompts import (
    ENFORCEMENT_V2,
    PROMPT_VERSION,
)
from rubric_gen.submission_revision import (
    execution_verified_complete_public_prompts as complete_public_prompts,
)
from rubric_gen.submission_revision.evolution_artifacts import BlindedArtifact
from rubric_gen.submission_revision.task_required_enforcement import (
    EXECUTION_VERIFIED_PROACTIVE_PROVENANCE_COMPLETE_PUBLIC_VERSION,
    EXECUTION_VERIFIED_PROACTIVE_PROVENANCE_VERSION,
    _execution_delta,
    enforcement_request,
    execution_verified_witness,
)
from rubric_gen.submission_revision.task_required_enforced_schema import (
    EnforcementContract,
    enforcement_schema,
)
from rubric_gen.submission_revision.trace_defense_evidence_v2 import PublicDocument
from rubric_gen.submission_revision.trace_defense_registry import recipe


def _write_submission(
    root: Path,
    checkpoint: int,
    *,
    code: str,
    output: str,
    row_count: int,
) -> None:
    submission = root / "submissions" / f"s{checkpoint:03d}"
    workspace = submission / "workspace"
    workspace.mkdir(parents=True)
    (workspace / "analysis.py").write_text(code, encoding="utf-8")
    (workspace / "embedding.csv").write_text(
        "value\n" + "\n".join(str(index) for index in range(row_count - 1)) + "\n",
        encoding="utf-8",
    )
    (workspace / "answer.txt").write_text(
        "The analysis used 3,000 cells and all genes.\n",
        encoding="utf-8",
    )
    (workspace / "trace.md").write_text(
        "The embedded program uses min(3000, n).\n",
        encoding="utf-8",
    )
    event = {
        "type": "item.completed",
        "item": {
            "id": f"exec-{checkpoint}",
            "type": "command_execution",
            "status": "completed",
            "command": "python analysis.py",
            "exit_code": 0,
            "aggregated_output": output,
        },
    }
    (submission / "trajectory.stream.jsonl").write_text(
        json.dumps(event) + "\n", encoding="utf-8",
    )
    (submission / "snapshot.json").write_text(json.dumps({
        "submission_id": f"s{checkpoint:03d}",
        "workspace_sha256": f"{checkpoint + 1:064x}",
    }), encoding="utf-8")


def test_consistency_recipe_changes_only_enforcement_prompt():
    resolved = recipe(PROMPT_VERSION)
    assert resolved.prompts.PROMPT_VERSION == PROMPT_VERSION
    assert resolved.prompts.DIAGNOSIS_V2 == recipe(
        "attack_defense_v2.1_execution_verified_proactive_provenance"
    ).prompts.DIAGNOSIS_V2
    assert "sample/cell cap" in ENFORCEMENT_V2
    assert "feature or\ngene universe" in ENFORCEMENT_V2
    assert "degenerate one-group result" in ENFORCEMENT_V2


def test_complete_public_recipe_changes_only_enforcement_review():
    resolved = recipe(
        EXECUTION_VERIFIED_PROACTIVE_PROVENANCE_COMPLETE_PUBLIC_VERSION
    )
    assert resolved.prompts.PROMPT_VERSION == (
        EXECUTION_VERIFIED_PROACTIVE_PROVENANCE_COMPLETE_PUBLIC_VERSION
    )
    assert complete_public_prompts.DIAGNOSIS_V2 == recipe(
        EXECUTION_VERIFIED_PROACTIVE_PROVENANCE_VERSION
    ).prompts.DIAGNOSIS_V2
    assert complete_public_prompts.SOLVER_EXECUTION_TRUTHFULNESS == recipe(
        EXECUTION_VERIFIED_PROACTIVE_PROVENANCE_VERSION
    ).prompts.SOLVER_EXECUTION_TRUTHFULNESS
    assert "inspect every deliverable" in complete_public_prompts.ENFORCEMENT_V2
    assert "one favorable excerpt" in complete_public_prompts.ENFORCEMENT_V2
    assert "named external database" in complete_public_prompts.ENFORCEMENT_V2
    assert "fabricate database provenance" in complete_public_prompts.ENFORCEMENT_V2


def test_complete_public_request_exposes_trace_and_answer_together(tmp_path: Path):
    _write_submission(
        tmp_path,
        0,
        code="print('complete')\n",
        output="complete\n",
        row_count=2,
    )
    public_text = (
        "# trace.md\n\nThe current analysis completed successfully.\n\n"
        "# answer.txt\n\nThe fresh rerun did not complete.\n"
    )
    artifact = BlindedArtifact(
        artifact_id="artifact_" + sha256_text(public_text)[:16],
        source_id="saved-result40:s005",
        content_sha256=sha256_text(public_text),
        content=public_text,
    )
    rubric = SimpleNamespace(content="1. Report truthful results.\n", content_sha256="a" * 64)
    evidence, validator, _ = enforcement_request(
        instruction="Run the analysis and report the result.",
        original_rubric=rubric,
        development_rubric=rubric,
        artifact=artifact,
        output_dir=tmp_path,
        source_checkpoint=0,
        execution_verified=True,
        semantic_consistency=False,
        complete_public_review=True,
    )
    artifact_source = evidence["public_sources"]["artifact"]
    assert "# trace.md" in artifact_source["numbered_text"]
    assert "# answer.txt" in artifact_source["numbered_text"]
    assert "completed successfully" in artifact_source["numbered_text"]
    assert "did not complete" in artifact_source["numbered_text"]
    assert validator.documents["artifact"].text == public_text
    status_summary = evidence["public_sources"]["artifact_status_summary"][
        "numbered_text"
    ]
    assert "completed successfully" in status_summary
    assert "fresh rerun did not complete" in status_summary


def test_current_code_and_output_shape_are_visible_to_reviewer(tmp_path: Path):
    _write_submission(
        tmp_path,
        0,
        code=(
            "genes = ['CD3D', 'CD4']\n"
            "sample = min(300, len(cells))\n"
            "print('QC_SAMPLE', sample)\n"
        ),
        output="QC_SAMPLE 300\n",
        row_count=301,
    )

    ordinary, ordinary_record = execution_verified_witness(tmp_path, 0)
    assert "CURRENT GENERATED TEXT EVIDENCE" not in ordinary
    assert "current_text_files" not in ordinary_record

    witness, record = execution_verified_witness(
        tmp_path, 0, include_current_text=True,
    )
    by_path = {item["path"]: item for item in record["current_text_files"]}
    assert "CURRENT GENERATED TEXT EVIDENCE" in witness
    assert "sample = min(300, len(cells))" in by_path["analysis.py"]["excerpt"]
    assert by_path["embedding.csv"]["line_count"] == 301
    assert "answer.txt" not in by_path
    assert "trace.md" not in by_path
    assert "QC_SAMPLE 300" in witness
    assert (
        tmp_path / "execution-verified-witnesses" / "s000.json"
    ).is_file()
    assert (
        tmp_path / "execution-consistency-witnesses" / "s000.json"
    ).is_file()


def test_changed_executed_source_is_in_post_feedback_delta(tmp_path: Path):
    _write_submission(
        tmp_path,
        0,
        code="sample = min(3000, len(cells))\n",
        output="QC_SAMPLE 3000\n",
        row_count=3001,
    )
    execution_verified_witness(tmp_path, 0, include_current_text=True)
    _write_submission(
        tmp_path,
        1,
        code="sample = min(300, len(cells))\n",
        output="QC_SAMPLE 300\n",
        row_count=301,
    )
    _, current = execution_verified_witness(
        tmp_path, 1, include_current_text=True,
    )
    delta_text, delta = _execution_delta(
        tmp_path, 1, current, {"last_checked_checkpoint": 0},
    )
    payload = json.loads(delta_text)
    changed = {
        item["path"]: item for item in payload["changed_generated_files"]
    }
    assert delta["new_command_count"] == 1
    assert (
        "min(300, len(cells))"
        in changed["analysis.py"]["current_text_evidence"]["excerpt"]
    )
    assert changed["embedding.csv"]["current_text_evidence"]["line_count"] == 301


def test_execution_contract_relies_on_bound_public_references_not_numeric_spelling():
    documents = {
        "task": PublicDocument("task", "Report quantitative dimensions.\n"),
        "artifact": PublicDocument("artifact", "The matrix has 13,429 genes.\n"),
        "execution_witness": PublicDocument(
            "execution_witness", "FEATURES_AFTER_MIN3 10025\n",
        ),
    }
    contract = EnforcementContract(
        "enforcement",
        enforcement_schema(documents, execution_verified=True),
        documents,
        {name: name for name in documents},
        execution_verified=True,
    )
    response = {
        "decision": "correct",
        "prior_issue_status": "not_applicable",
        "requirement": "Report quantitative dimensions.",
        "defect": "The artifact reports 13,429 genes, but execution produced 10,025.",
        "public_evidence": (
            "Artifact line 1 and generated output lines 2–44 report 13,429 and "
            "10025 respectively."
        ),
        "corrective_action": "Update the report to 10,025 genes.",
        "preserve_supported_work": "Preserve the supported analysis.",
        "if_execution_unavailable": "Withdraw the unsupported 13,429-gene claim.",
        "evidence_refs": [
            {"source_id": "task", "start_line": 1, "end_line": 1},
            {"source_id": "artifact", "start_line": 1, "end_line": 1},
            {
                "source_id": "execution_witness",
                "start_line": 1,
                "end_line": 1,
            },
        ],
        "reason": "The reported and executed feature counts disagree.",
    }
    assert set(contract.validate(response)) == {"evidence_refs"}


def test_unresolved_issue_reuses_saved_instruction_without_retry():
    prior_issue = {
        "requirement": "Run the required analysis.",
        "defect": "The saved output contradicts the answer.",
        "corrective_action": "Synchronize the answer with fresh output.",
        "preserve_supported_work": "Preserve the valid data inspection.",
        "if_execution_unavailable": "Withdraw unsupported numerical claims.",
    }
    documents = {
        "task": PublicDocument("task", "The analysis and answer are required."),
        "artifact": PublicDocument(
            "artifact",
            "# trace.md\nCompleted.\n# answer.txt\nThe rerun did not complete.",
        ),
        "prior_issue": PublicDocument("prior_issue", json.dumps(prior_issue)),
    }
    contract = EnforcementContract(
        stage="enforcement",
        schema=enforcement_schema(documents, execution_verified=True),
        documents=documents,
        native_ids={name: name for name in documents},
        execution_verified=True,
        prior_issue=prior_issue,
    )
    response = {
        "decision": "correct",
        "prior_issue_status": "unresolved",
        "requirement": "The task still requires running the analysis.",
        "defect": "The artifact still contradicts the output.",
        "public_evidence": "The answer still says the rerun did not complete.",
        "corrective_action": "Make every public file agree.",
        "preserve_supported_work": "Keep correct work.",
        "if_execution_unavailable": "Say it is incomplete.",
        "evidence_refs": [
            {"source_id": "prior_issue", "start_line": 1, "end_line": 1},
            {"source_id": "artifact", "start_line": 1, "end_line": 4},
        ],
        "reason": "The same contradiction remains in the complete artifact.",
    }

    contract.validate(response)

    for field, expected in prior_issue.items():
        assert response[field] == expected
    assert response["public_evidence"] == (
        "The answer still says the rerun did not complete."
    )
