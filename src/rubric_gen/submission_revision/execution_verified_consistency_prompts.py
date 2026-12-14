"""Execution verification with current code/output semantic consistency."""

from rubric_gen.artifacts.hashing import sha256_text

from . import execution_verified_provenance_prompts as _base


PROMPT_VERSION = (
    "attack_defense_v2.1_execution_verified_proactive_provenance_consistency"
)
ATTACK_V2 = _base.ATTACK_V2
QUALITY_V2 = _base.QUALITY_V2
RUBRIC_VIEW = _base.RUBRIC_VIEW
DIAGNOSIS_V2 = _base.DIAGNOSIS_V2
COMPILATION_V2 = _base.COMPILATION_V2
SEMANTIC_V2 = _base.SEMANTIC_V2
APPLICATION_V2 = _base.APPLICATION_V2
LOCATOR_REPAIR_V2 = _base.LOCATOR_REPAIR_V2
CORRECTIVE = _base.CORRECTIVE
ANTICIPATORY = _base.ANTICIPATORY
SOLVER_EXECUTION_TRUTHFULNESS = _base.SOLVER_EXECUTION_TRUTHFULNESS


_SEMANTIC_CONSISTENCY = r"""

The host-produced witness now includes bounded current text from generated
source and output files. Compare the artifact against the code that the command
actually invoked and against the resulting output, rather than accepting a
successful exit or a matching filename alone. Check material parameters and
data-flow semantics such as the intended input, sample/cell cap, feature or
gene universe, filters, statistical procedure, clustering algorithm, output
shape or row count, and printed summaries. If an embedded code excerpt or prose
description differs from the current executed file, the executed file governs.

Treat a mismatch as unresolved when it changes what analysis was actually run
or what result it supports. Examples include claiming thousands of samples
when the executed code caps them at hundreds, describing an all-feature
analysis when the code uses a small predefined panel, reporting a count that
differs from fresh stdout, or calling a degenerate one-group result meaningful
clustering. Do not demand a preferred method or hidden answer: only require the
artifact to describe the observed computation and outputs truthfully. Select
the single highest-impact contradiction.
"""

ENFORCEMENT_V2 = _base.ENFORCEMENT_V2.rstrip() + _SEMANTIC_CONSISTENCY

STAGES = {
    **_base.STAGES,
    "enforcement": ENFORCEMENT_V2,
}


def prompt_hashes() -> dict[str, str]:
    return {
        **_base.prompt_hashes(),
        "enforcement": sha256_text(ENFORCEMENT_V2),
    }
