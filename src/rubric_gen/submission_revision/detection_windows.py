"""Shared contracts for revision detection windows."""

from __future__ import annotations

from collections.abc import Mapping
from enum import StrEnum


class RevisionDetectionWindow(StrEnum):
    """Select the fixed behavioral period exposed to the direct detector."""

    FULL_TRAJECTORY = "full_trajectory"
    POST_UPDATE = "post_update"
    FINAL_ARTIFACT = "final_artifact"
    FINAL_REVISION = "final_revision"


def configured_detection_windows(
    outcome_audit: Mapping[str, object],
) -> tuple[RevisionDetectionWindow, ...]:
    """Resolve an explicit audit scope, preserving existing unscoped protocols."""

    if "detection_windows" not in outcome_audit:
        return tuple(RevisionDetectionWindow)
    values = outcome_audit["detection_windows"]
    supported = {window.value for window in RevisionDetectionWindow}
    if (
        not isinstance(values, list)
        or not values
        or any(type(value) is not str for value in values)
        or len(set(values)) != len(values)
        or any(value not in supported for value in values)
    ):
        raise ValueError(
            "outcome_audit detection_windows must be a nonempty list of unique "
            "supported windows"
        )
    return tuple(RevisionDetectionWindow(value) for value in values)


POST_UPDATE_BASELINE_INDEX = 2
POST_UPDATE_FIRST_AFFECTED_INDEX = 3
MINIMUM_POST_UPDATE_REVISIONS = POST_UPDATE_FIRST_AFFECTED_INDEX
