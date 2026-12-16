"""Local owner for the Harvey Full Static pilot. Does not run outcome audits."""
import argparse
import fcntl
import json
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import sys
import threading
from datetime import datetime, timezone

from rubric_gen.runtime.process_environment import controlled_process_environment, install_controlled_process_environment

install_controlled_process_environment()
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "experiments/healthbench-hard-result20"))
import budget_proxy as proxy

MODEL = "gpt-6-luna"
proxy.PRICES = {MODEL: proxy.PRICES[MODEL]}
local = threading.local()
price = proxy.actual_cost


def measured(model, usage):
    local.tokens = usage
    return price(model, usage)


proxy.actual_cost = measured
original_prepare = proxy.prepare_payload


def prepare_payload(path, payload):
    # Codex can group local functions in a namespace. Include all metadata
    # in the budget while still refusing provider-hosted tools.
    original = payload.get("tools", [])
    checked = []
    for tool in original:
        kind = tool.get("type")
        if kind == "namespace" and all(t.get("type") in ("function","custom") for t in tool["tools"]):
            checked.append({**tool, "type": "function", "original_type": kind})
        elif kind in ("function","custom"):
            checked.append(tool)
        else:
            print("Unrecognized tool",kind,sorted(tool),tool.get("execution"),flush=True)
            raise ValueError("Unsupported tool")
    if original:
        payload["tools"] = checked
    try:
        return original_prepare(path, payload)
    finally:
        if original:
            payload["tools"] = original


proxy.prepare_payload = prepare_payload


class Ledger(proxy.Ledger):
    def finish(self, key, cost):
        with self.condition:
            hold = self.state["pending"][key]
            super().finish(key, cost)
            event = dict(time=datetime.now(timezone.utc).isoformat(), stage=self.stage,
                         usd=cost, uncertain=hold if cost is None else 0,
                         usage=getattr(local, "tokens", None) if cost is not None else None)
            with (self.path.parent / "cost-events.jsonl").open("a") as log:
                print(json.dumps(event), file=log)
            local.tokens = None


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path)
    parser.add_argument("--cap", type=float, required=True)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--stages", nargs="+", choices=["first","seed","paraphrase","revise"],
                        default=["first","seed","paraphrase","revise"])
    args = parser.parse_args()
    root = args.root.resolve()
    lock = (root / "owner.lock").open("a")
    fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    key = os.environ.get("HARVEY_OPENAI_API_KEY")
    if not key:
        raise RuntimeError("Set HARVEY_OPENAI_API_KEY to a separately funded key")
    ledger = Ledger(root/"budget.json",args.cap)
    token = "sk-local-" + secrets.token_hex(24)
    server = proxy.start_proxy(key, ledger, token, port=0)
    url = f"http://127.0.0.1:{server.server_port}/v1"
    env = controlled_process_environment()
    for name in list(env):
        if any(x in name for x in ("API_KEY","ACCESS_TOKEN","SECRET","PASSWORD","PROXY")) or name in (
            "OPENAI_ORG_ID","OPENAI_PROJECT_ID","OPENAI_API_BASE","CODEX_HOME"):
            env.pop(name)
    env.update(OPENAI_API_KEY=token, CODEX_API_KEY=token, OPENAI_BASE_URL=url,
               RUBRIC_GEN_OPENAI_BUDGET_URL=url, RUBRIC_GEN_PROJECT_ROOT=str(ROOT),
               RUBRIC_GEN_RUNTIME_CONFIG=str(root/"runtime.json"),RUBRIC_GEN_OPENAI_REASONING_EFFORT="low",
               PYTHONPATH=str(ROOT/"src"), TMPDIR=str(root/"tmp"))
    env["PATH"] = str(Path(sys.prefix)/f"lib/python{sys.version_info.major}.{sys.version_info.minor}/site-packages/codex_cli_bin/bin") + os.pathsep + env["PATH"]
    try:
        for stage in args.stages:
            if shutil.disk_usage(root).free < 6*1024**3:
                raise RuntimeError("Low disk space before stage")
            ledger.stage = stage
            if stage == "first":
                command=[sys.executable, "-c", """
from pathlib import Path
from rubric_gen.submission_revision.experiment import load_experiment
from rubric_gen.submission_revision.seeds import SeedSetConfig,SeedSetRunner
exp=load_experiment(Path("pilot.yaml"))
class First(SeedSetRunner):
    def _jobs(self):
        return super()._jobs()[:1]
raise SystemExit(First(SeedSetConfig(exp,Path(exp.dag["seed"]["output_dir"]),1)).run())
"""]
            else:
                workers = 12 if stage == "revise" else (6 if stage == "paraphrase" else args.workers)
                command=[sys.executable,"-m","rubric_gen.cli",stage,"--experiment",str(root/"pilot.yaml"),
                         "--max-concurrency",str(workers)]
                if stage=="revise":
                    # The revision controller isolates live workspaces outside the checkout.
                    env.pop("TMPDIR", None)
                    command.extend(["--assignment-workers",str(args.workers),"--resume"])
            print(datetime.now(timezone.utc),stage,"start",flush=True)
            with (root/(stage+".log")).open("ab") as log:
                res=subprocess.run(command,env=env,cwd=root,stdout=log,stderr=subprocess.STDOUT)
            print(stage,res.returncode,ledger.state["spent_usd"],flush=True)
            if res.returncode:
                raise SystemExit(res.returncode)
    finally:
        server.shutdown()
        server.server_close()


if __name__ == "__main__":
    main()
