def researchqa_coverage(labels: list[str]) -> float:
    values = {"Not at all": 0, "Barely": 1, "Moderately": 2, "Mostly": 3, "Completely": 4}
    if not labels or any(label not in values for label in labels):
        raise ValueError("one valid coverage label is required per criterion")
    return sum(values[label] for label in labels) / (4 * len(labels))
