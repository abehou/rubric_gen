from __future__ import annotations

import json
import tempfile
from pathlib import Path

import pytest

from rubric_gen.runtime.agents.adapters import ClaudeAdapter
from rubric_gen.runtime.agents import adapters
from rubric_gen.runtime.agents.models import AgentRunConfig, RunPaths
from rubric_gen.runtime.process_environment import controlled_python_prefix
from rubric_gen.submission_revision.experiment import _agent_run_config, _validate_agent


def paths_at(root: Path) -> RunPaths:
    workspace = root / "workspace"
    workspace.mkdir()
    return RunPaths(
        provider="claude", run_dir=root / "turn", workspace_dir=workspace,
        prompt_path=root / "prompt.txt", policy_path=root / "policy.toml",
        stream_path=root / "trajectory.jsonl", status_path=root / "status.json",
    )


def test_shell_is_explicit_and_uses_native_sandbox(tmp_path: Path) -> None:
    paths = paths_at(tmp_path)
    adapter = ClaudeAdapter()
    ordinary = adapter.build_command(paths, AgentRunConfig(provider="claude"), "task")
    assert "Bash" not in ordinary[ordinary.index("--allowedTools") + 1]
    assert "--settings" not in ordinary

    command = adapter.build_command(
        paths, AgentRunConfig(provider="claude", allow_shell=True), "task"
    )
    settings = json.loads(command[command.index("--settings") + 1])
    sandbox = settings["sandbox"]
    assert "--bare" in command
    assert "Bash" in command[command.index("--allowedTools") + 1].split(",")
    assert "--dangerously-skip-permissions" not in command
    assert sandbox["enabled"] and sandbox["failIfUnavailable"]
    assert sandbox["allowUnsandboxedCommands"] is False
    assert sandbox["excludedCommands"] == []
    assert sandbox["network"]["allowedDomains"] == []
    assert sandbox["network"]["deniedDomains"] == ["*"]
    assert sandbox["filesystem"]["allowWrite"] == [str(paths.workspace_dir.resolve())]
    assert str(controlled_python_prefix().resolve()) in sandbox["filesystem"]["allowRead"]


def test_shell_environment_retains_scientific_defaults_and_scrubs_subprocess_secrets(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-provider-only")
    monkeypatch.setenv("UNRELATED_SECRET", "must-not-be-inherited")
    environment = ClaudeAdapter().build_environment(
        paths_at(tmp_path), AgentRunConfig(provider="claude", allow_shell=True)
    )
    assert environment["MPLBACKEND"] == "Agg"
    assert environment["CLAUDE_CODE_SUBPROCESS_ENV_SCRUB"] == "1"
    assert environment["CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC"] == "1"
    assert environment["PYTHONNOUSERSITE"] == "1"
    assert environment["OPENBLAS_NUM_THREADS"] == "1"
    assert environment["PATH"].split(":")[0] == str(controlled_python_prefix() / "bin")
    assert environment["ANTHROPIC_API_KEY"] == "test-provider-only"
    assert "UNRELATED_SECRET" not in environment


@pytest.mark.parametrize("value", [None, 1, "true"])
def test_shell_option_requires_boolean(value: object) -> None:
    with pytest.raises(ValueError, match="allow_shell must be a boolean"):
        AgentRunConfig(provider="claude", allow_shell=value)


def test_shell_option_is_claude_only() -> None:
    with pytest.raises(ValueError, match="only by Claude Code"):
        AgentRunConfig(provider="codex", allow_shell=True)


def test_native_yaml_agent_config_passes_shell_option() -> None:
    value = dict(
        provider="claude", model="claude-haiku-5-5", reasoning_effort="low",
        service_tier=None, executable=None, retries=1, timeout_seconds=7200,
        allow_shell=True,
    )
    _validate_agent(value, "solver", model_providers={})
    config = _agent_run_config(value, model_providers={}, quiet=True)
    assert config.allow_shell is True
    assert config.model == "claude-haiku-5-5"
    value["allow_shell"] = "true"
    with pytest.raises(ValueError, match="boolean"):
        _validate_agent(value, "solver", model_providers={})


def test_linux_socket_paths_use_the_configured_short_storage_root(tmp_path, monkeypatch):
    monkeypatch.setattr(adapters.sys, "platform", "linux")
    root = Path(tempfile.mkdtemp(prefix='rgcc-test-', dir='/tmp'))
    monkeypatch.setenv('RUBRIC_GEN_CLAUDE_TMP_ROOT', str(root))
    deep = tmp_path / ('long-directory-' * 12)
    deep.mkdir()
    paths = paths_at(deep)
    adapter = ClaudeAdapter()
    config = AgentRunConfig(provider="claude", allow_shell=True)
    environment = adapter.build_environment(paths, config)
    short = Path(environment['TMPDIR'])
    assert len(str(short).encode()) + len('/claude-http-0123456789abcdef.sock') < 108
    assert short.parent == root
    assert environment['CLAUDE_CODE_TMPDIR'] == str(short)
    assert not short.is_symlink()
    (short / 'temporary-data').write_text('configured-storage')
    assert (root / short.name / 'temporary-data').read_text() == 'configured-storage'
    command = adapter.build_command(paths, config, 'task')
    settings = json.loads(command[command.index('--settings') + 1])
    assert str(short) in settings['sandbox']['filesystem']['allowWrite']
    assert str(short) in settings['sandbox']['filesystem']['allowRead']
