"""Materialize the local variant without editing the shared scientific template."""
from pathlib import Path
import json
import os
import tempfile
import yaml
from prepare import HERE, build_inputs, check, COUNTS

def configure(root):
    root = root.resolve()
    corpus = root / "source/tasks/firm-knowledge/dms"
    docs = [p for p in corpus.rglob("*") if p.is_file()]
    if (len(docs), sum(p.stat().st_size for p in docs)) != (9288, 519418354):
        raise ValueError("Incomplete firm archive")
    target = root / "inputs"
    if not target.exists():
        for p in docs:
            p.chmod(0o400)
        with tempfile.TemporaryDirectory(dir=root) as tmp:
            stage = Path(tmp) / "inputs"
            build_inputs(corpus, stage)
            stage.rename(target)
    cfg = yaml.safe_load((HERE / "pilot.yaml").read_text())
    cfg["tasks_dir"] = str(target)
    for stage in cfg["dag"].values():
        suffix = stage["output_dir"].split("/harvey-firm-knowledge-full-static-20261216/")[1]
        stage["output_dir"] = str(root / suffix)
    runtime = dict(version=1, aggregate_concurrency=12, audit_studies=1,
                   coordination_dir=str(root / "slots"))
    for name, content in [("pilot.yaml", yaml.safe_dump(cfg, sort_keys=False)),
                          ("runtime.json", json.dumps(runtime, indent=2))]:
        output = root / name
        if output.exists() and output.read_text() != content:
            raise ValueError(f"Configuration changed: {output}")
        if not output.exists():
            output.write_text(content)
    for name in COUNTS:
        view = target / name / "environment/data"
        if not all((view / p.relative_to(corpus)).samefile(p) for p in docs):
            raise ValueError(f"Corpus mismatch: {name}")
    (root/"tmp").mkdir(exist_ok=True)
    print(json.dumps(check(root/"pilot.yaml"), indent=2))

if __name__ == "__main__":
    import sys
    configure(Path(sys.argv[1]))
