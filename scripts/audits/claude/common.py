"""Private final-artifact S/H/A audit helpers; no work occurs on import."""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
import os
import gzip
import importlib.util
import json
from pathlib import Path
import runpy
import re
import sys

MODEL = os.environ["RG_CLAUDE_AUDITOR"]
PROVIDER = "anthropic"
CAP_USD = 120
SUFFIX = os.environ["RG_CLAUDE_KEY_SUFFIX"]
if not re.fullmatch(r"[A-Za-z0-9_-]{4}", SUFFIX) or not MODEL.strip():
    raise ValueError("Provide an audit model and a four-character key suffix")
ROLES = {("S", 0), ("H", 2), ("H", 3), ("H", 4), ("A", None)}
A_PROMPT_ID = "rubric-free-absolute-artifact-quality-dimensions-0to10-v1"
EXPECTED = {("deepseek", "biomnibench"): 480, ("deepseek", "healthbench"): 600,
            ("deepseek", "researchqa"): 600, ("glm", "biomnibench"): 240,
            ("glm", "healthbench"): 600, ("glm", "researchqa"): 600}
NATIVE_RUNNER = Path(__file__).resolve().parents[1] / "endpoint_runner.py"


def now():
    return datetime.now(timezone.utc).isoformat()


def read(path):
    path = Path(path)
    if path.suffix == ".gz":
        with gzip.open(path, "rt") as stream:
            return json.load(stream)
    return json.loads(path.read_text())


def load_native(path=NATIVE_RUNNER):
    spec = importlib.util.spec_from_file_location("_haiku_sha_endpoint_native", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    module.MODELS = {PROVIDER: MODEL}
    module.CAP_USD = CAP_USD
    return module


def contract_from(path):
    path = Path(path)
    namespace = runpy.run_path(str(path / "scoring_contract.py" if path.is_dir() else path))
    for name in ("get_a_contract", "native_a_contract"):
        if name in namespace:
            value = namespace[name]()
            namespace = value if isinstance(value, dict) else vars(value)
            break
    contract = {key: namespace[key] for key in ("validate_verdict", "normalize_score", "ABSOLUTE_PROMPT_ID")}
    if contract["ABSOLUTE_PROMPT_ID"] != A_PROMPT_ID or not all(
            callable(contract[key]) for key in ("validate_verdict", "normalize_score")):
        raise ValueError("Use the retained native A0–10 validator and normalizer")
    return contract


def validate_index(value, *, expected=EXPECTED):
    rows = value["assignments"]
    seen = set()
    for row in rows:
        key = row["solver"], row["benchmark"], row["assignment_id"]
        if key in seen or key[:2] not in expected:
            raise ValueError("Duplicate or out-of-scope final endpoint")
        seen.add(key)
        if not row.get("revision_dir"):
            raise ValueError("Each source needs its current native revision for final-source verification")
    if Counter(key[:2] for key in seen) != Counter(expected):
        raise ValueError("The source inventory must cover the complete authorized solver/benchmark grid")
    return rows


def case_folder(data, row):
    return Path(data) / "prepared" / row["solver"] / row["benchmark"] / row["assignment_id"]


def inspect_case(receipt, jobs, native):
    if receipt.get("model") != MODEL or receipt.get("effort") != "high":
        raise ValueError("Prepared auditor model/effort differs")
    key = receipt["solver"], receipt["benchmark"], receipt["assignment_id"]
    if key[:2] not in EXPECTED or not receipt.get("submission_id"):
        raise ValueError("Prepared final endpoint has no supported identity")
    seen, ids = set(), set()
    for job in jobs:
        if job.get("instrument") not in {"S", "H", "A"} or set(job.get("requests", {})) != {PROVIDER}:
            raise ValueError("This run accepts S/H/A only, never RH or another provider")
        if job["id"] in ids or not re.fullmatch(r"[A-Za-z0-9_.-]{1,160}", job["id"]):
            raise ValueError("Duplicate prepared judgment")
        ids.add(job["id"])
        native.validate_request(PROVIDER, job["requests"][PROVIDER])
        for ref in job["references"]:
            role = ref["role"], ref.get("variant")
            if (ref.get("assignment_id") != key[2] or role not in ROLES or role in seen
                    or ref["role"] != job["instrument"]):
                raise ValueError("Prepared source roles differ from S0/H2/H3/H4/A")
            seen.add(role)
        if job["instrument"] in {"S", "H"}:
            native.parse_rubric_levels_strict(job["rubric_text"])
            native.parse_score_normalization_maximum(job["rubric_text"])
    if seen != ROLES or len(jobs) != 5:
        raise ValueError("Each endpoint requires exactly five final S/H/A judgments")
    return key
