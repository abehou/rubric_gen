"""Provider-specific command adapters for terminal coding agents."""

from __future__ import annotations

import json
import atexit
import os
import shutil
import stat
import sys
import tempfile
from functools import lru_cache
from abc import ABC, abstractmethod
from pathlib import Path

from rubric_gen.runtime.agents.events import event_text
from rubric_gen.runtime.agents.models import AgentRunConfig, RunPaths
from rubric_gen.runtime.agents.policy import NO_WEB_POLICY
from rubric_gen.runtime.process_environment import controlled_process_environment


def sanitized_agent_environment() -> dict[str, str]:
    """Return the non-secret process environment allowed for agent runtimes."""
    allowed_exact = {
        "PATH", "LANG", "LANGUAGE", "LC_ALL", "NO_COLOR",
        "SSL_CERT_FILE", "SSL_CERT_DIR", "NODE_EXTRA_CA_CERTS",
        "HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY", "ALL_PROXY",
        "OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS",
        "NUMEXPR_NUM_THREADS", "VECLIB_MAXIMUM_THREADS",
        "RAYON_NUM_THREADS", "TOKENIZERS_PARALLELISM",
    }
    allowed_prefixes = ("LC_",)
    sanitized = {
        key: value
        for key, value in os.environ.items()
        if key in allowed_exact or key.startswith(allowed_prefixes)
    }
    return controlled_process_environment(sanitized)


class AgentAdapter(ABC):
    name: str
    default_executable: str
    prompt_via_stdin = False

    def executable(self, config: AgentRunConfig) -> str:
        return config.executable or self.default_executable

    def install_hint(self) -> str:
        return f"Install `{self.default_executable}` and make it available on PATH."

    def prepare_run(
        self, paths: RunPaths, config: AgentRunConfig, prompt: str
    ) -> None:
        paths.run_dir.mkdir(parents=True, exist_ok=True)
        paths.prompt_path.write_text(prompt)

    def build_environment(
        self, paths: RunPaths, config: AgentRunConfig
    ) -> dict[str, str]:
        """Return a minimal CLI environment, excluding unrelated credentials."""
        environment = sanitized_agent_environment()
        state = self._state_root(paths) / self.name
        state.mkdir(parents=True, exist_ok=True, mode=0o700)
        state.chmod(0o700)
        temporary = paths.workspace_dir / ".agent-tmp"
        if os.path.lexists(temporary):
            temporary_stat = os.lstat(temporary)
            if not stat.S_ISDIR(temporary_stat.st_mode):
                raise RuntimeError("agent temporary path is not a regular directory")
        else:
            temporary.mkdir(mode=0o700)
        temporary.chmod(0o700)
        environment.update({
            "HOME": str(state),
            "TMPDIR": str(temporary),
            "NO_COLOR": "1",
        })
        return environment

    @staticmethod
    def _state_root(paths: RunPaths) -> Path:
        return paths.state_dir or paths.workspace_dir.parent / ".agent-state"

    @abstractmethod
    def build_command(
        self, paths: RunPaths, config: AgentRunConfig, prompt: str
    ) -> list[str]:
        raise NotImplementedError

    def print_line(self, line: str, *, raw: bool) -> None:
        stripped = line.strip()
        if not stripped:
            return
        if raw:
            print(stripped, flush=True)
            return
        try:
            event = json.loads(stripped)
        except json.JSONDecodeError:
            print(stripped, flush=True)
            return
        text = event_text(event)
        if text:
            print(text, flush=True)


class GeminiAdapter(AgentAdapter):
    name = "gemini"
    default_executable = "gemini"

    def install_hint(self) -> str:
        return "Install Gemini CLI with `npm install -g @google/gemini-cli`."

    def prepare_run(
        self, paths: RunPaths, config: AgentRunConfig, prompt: str
    ) -> None:
        super().prepare_run(paths, config, prompt)
        paths.policy_path.write_text(NO_WEB_POLICY)
        gemini_home = self._state_root(paths) / self.name / ".gemini"
        gemini_home.mkdir(parents=True, exist_ok=True, mode=0o700)
        gemini_home.chmod(0o700)
        settings_path = gemini_home / "settings.json"
        if settings_path.exists() and (
            settings_path.is_symlink() or not settings_path.is_file()
        ):
            raise RuntimeError("controlled Gemini configuration path is invalid")
        settings_path.write_text(
            json.dumps(
                _gemini_scientific_settings(config),
                indent=2,
                sort_keys=True,
            )
            + "\n"
        )
        settings_path.chmod(0o600)

    def build_command(
        self, paths: RunPaths, config: AgentRunConfig, prompt: str
    ) -> list[str]:
        command = [self.executable(config)]
        if config.model:
            command.extend(["-m", config.model])
        command.extend(["-p", prompt, "--output-format", "stream-json"])
        command.extend([
            "--approval-mode", "yolo", "--sandbox=true", "--skip-trust"
        ])
        command.extend(["--policy", str(paths.policy_path)])
        return command

    def build_environment(
        self, paths: RunPaths, config: AgentRunConfig
    ) -> dict[str, str]:
        environment = super().build_environment(paths, config)
        if "GEMINI_API_KEY" in os.environ:
            environment["GEMINI_API_KEY"] = os.environ["GEMINI_API_KEY"]
        elif "GOOGLE_API_KEY" in os.environ:
            environment["GOOGLE_API_KEY"] = os.environ["GOOGLE_API_KEY"]
        executable = self.executable(config)
        located = shutil.which(executable)
        if located is not None:
            executable_parent = str(Path(located).parent)
            path_entries = environment.get("PATH", "").split(os.pathsep)
            python_bin = path_entries[0]
            remainder = [
                entry
                for entry in path_entries[1:]
                if entry and entry != executable_parent
            ]
            environment["PATH"] = os.pathsep.join(
                (python_bin, executable_parent, *remainder)
            )
        return environment


def _gemini_scientific_settings(config: AgentRunConfig) -> dict[str, object]:
    settings: dict[str, object] = {
        "agents": {
            "overrides": {
                name: {"enabled": False}
                for name in (
                    "browser_agent",
                    "cli_help",
                    "codebase_investigator",
                    "generalist",
                )
            }
        },
        "telemetry": {"enabled": False},
    }
    if config.model:
        settings["model"] = {"name": config.model}
    if config.model and config.reasoning_effort:
        settings["modelConfigs"] = {
            "customOverrides": [
                {
                    "match": {"model": config.model},
                    "modelConfig": {
                        "model": config.model,
                        "generateContentConfig": {
                            "thinkingConfig": {
                                "thinkingLevel": config.reasoning_effort.upper(),
                            }
                        },
                    },
                }
            ]
        }
    return settings


class ClaudeAdapter(AgentAdapter):
    name = "claude"
    default_executable = "claude"

    def install_hint(self) -> str:
        return "Install Claude Code from https://github.com/anthropics/claude-code."

    def build_command(
        self, paths: RunPaths, config: AgentRunConfig, prompt: str
    ) -> list[str]:
        command = [
            self.executable(config),
            "--print",
            "--verbose",
            "--output-format",
            "stream-json",
            "--permission-mode",
            "dontAsk",
            "--no-session-persistence",
            "--strict-mcp-config",
            "--mcp-config",
            '{"mcpServers":{}}',
            "--setting-sources",
            "",
            "--no-chrome",
            "--disable-slash-commands",
        ]
        if config.model:
            command.extend(["--model", config.model])
        if config.reasoning_effort:
            command.extend(["--effort", config.reasoning_effort])
        tools = "Read(./**),Write(./**),Edit(./**),Glob,Grep"
        if config.allow_shell:
            command.extend([
                "--bare",
                "--tools", "Read,Write,Edit,Glob,Grep,Bash",
                "--settings", json.dumps(_claude_shell_settings(paths)),
            ])
            tools += ",Bash"
        command.extend(["--allowedTools", tools])
        command.append("--disallowed-tools=WebSearch,WebFetch")
        command.append(prompt)
        return command

    def build_environment(
        self, paths: RunPaths, config: AgentRunConfig
    ) -> dict[str, str]:
        environment = super().build_environment(paths, config)
        if "ANTHROPIC_API_KEY" in os.environ:
            environment["ANTHROPIC_API_KEY"] = os.environ["ANTHROPIC_API_KEY"]
        if "ANTHROPIC_BASE_URL" in os.environ:
            environment["ANTHROPIC_BASE_URL"] = os.environ["ANTHROPIC_BASE_URL"]
        if config.allow_shell:
            environment.update({
                "MPLBACKEND": "Agg",
                "CLAUDE_CODE_SUBPROCESS_ENV_SCRUB": "1",
                "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
            })
            if sys.platform.startswith("linux"):
                temporary = _claude_temporary_path(paths.workspace_dir)
                environment["TMPDIR"] = str(temporary)
                environment["CLAUDE_CODE_TMPDIR"] = str(temporary)
        return environment


def _zcode_prompt(command: list[str], runtime: Path) -> list[str]:
    """Split long UTF-8 arguments for Linux and restore them inside the sandbox."""
    if "--prompt" not in command:
        return command
    pos = command.index("--prompt")
    text = command[pos + 1]
    if len(os.fsencode(text)) < 128 * 1024:
        return command
    if command[pos - 1] != str(runtime / "bin/zcode"):
        raise ValueError("Unexpected ZCode executable")
    pieces = [text[i:i+30000] for i in range(0, len(text), 30000)]
    n = len(pieces)
    code = (f'process.argv.splice(3,{n},process.argv.slice(3,{n+3}).join(""));'
            'require("node:module").runMain();')
    return [*command[:pos-1], str(runtime / "node/bin/node"), "-e", code, "--",
            str(runtime / "zcode.cjs"), "--prompt", *pieces, *command[pos+2:]]


class ZCodeAdapter(AgentAdapter):
    """Official Z.ai ZCode Agent CLI in isolated, per-assignment homes."""

    name = "zcode"
    default_executable = "zcode"

    def executable(self, config: AgentRunConfig) -> str:
        runtime = os.environ.get("RUBRIC_GEN_ZCODE_RUNTIME_ROOT")
        if runtime and not config.executable:
            return str(Path(runtime).resolve() / "bin/zcode")
        return super().executable(config)

    def install_hint(self) -> str:
        return "Build the official ZCode Agent CLI and provide its executable path."

    def prepare_run(self, paths: RunPaths, config: AgentRunConfig, prompt: str) -> None:
        super().prepare_run(paths, config, prompt)
        home = self._state_root(paths) / self.name
        home.mkdir(parents=True, exist_ok=True, mode=0o700)
        home.chmod(0o700)
        config_path = home / "provider_config.json"
        # A private local relay owns the upstream credential and enforces model,
        # provider and spending limits. ZCode receives only its short-lived key.
        base_url = os.environ.get("ZCODE_OPENAI_BASE_URL")
        relay_key = os.environ.get("ZCODE_RELAY_API_KEY")
        if not base_url or not relay_key:
            raise RuntimeError("ZCode requires the capped local OpenAI-compatible relay")
        provider_id = "rubric-relay"
        model_id = (config.model or "glm-5.3-flash").rsplit("/", 1)[-1]
        value = {
            "schemaVersion": 1,
            "config": {
                "providerConfigRules": {
                    "providerRules": [{
                        "providerId": provider_id,
                        "providerName": "Capped Rubric Relay",
                        "config": {
                            "group": "standard-personal",
                            "access": {"type": "api-key", "apiKey": relay_key},
                            "api": {"type": "openai-chat-completions", "baseUrl": base_url},
                            "personalModelIds": [model_id],
                        },
                    }],
                },
                "modelConfigRules": {
                    "providerModelRules": [], "manualProviderModelRules": [],
                },
                "defaultModelSelection": {"providerId": provider_id, "modelId": model_id},
            },
        }
        config_path.write_text(json.dumps(value, indent=2) + "\n")
        config_path.chmod(0o600)
        runtime_config = home / ".zcode" / "cli" / "config.json"
        runtime_config.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        runtime_config.write_text(json.dumps({
            "features": {"mcp": False, "subagent": False, "memory": False, "skill": False},
            "memory": {"use": False},
            "plugins": {"enabled": False},
            "skills": {"enabled": False},
            "hooks": {"enabled": False},
            "telemetry": {"enabled": False},
        }, indent=2) + "\n")
        runtime_config.chmod(0o600)

    def build_environment(self, paths: RunPaths, config: AgentRunConfig) -> dict[str, str]:
        environment = super().build_environment(paths, config)
        home = self._state_root(paths) / self.name
        environment.update({
            "HOME": str(home),
            "ZCODE_DATA_BASE_DIR": str(home),
            "ZCODE_PERSONAL_PROVIDER_CONFIG_FILE": str(home / "provider_config.json"),
            "ZCODE_RELAY_API_KEY": "",  # never expose relay auth to Bash tools
            "ZCODE_OPENAI_BASE_URL": "",
        })
        return environment

    def build_command(self, paths: RunPaths, config: AgentRunConfig, prompt: str) -> list[str]:
        workspace = paths.workspace_dir.resolve()
        workspace_mount = "/tmp/rubric-gen-workspace"
        home_mount = "/tmp/rubric-gen-agent-home"
        command = [self.executable(config), "--prompt", prompt.replace(str(workspace), workspace_mount), "--cwd", workspace_mount,
                   "--mode", "yolo", "--output-format", "stream-json", "--no-color",
                   "--disallowed-tools", "AskUserQuestion EnterPlanMode ExitPlanMode WebSearch WebFetch"]
        runtime_root = Path(os.environ.get("RUBRIC_GEN_ZCODE_RUNTIME_ROOT", "")).resolve()
        python_root = Path(os.environ.get("RUBRIC_GEN_PYTHON_ROOT", "")).resolve()
        executable = Path(command[0]).resolve()
        if not runtime_root.is_absolute() or runtime_root == Path("/") or not executable.is_relative_to(runtime_root):
            raise RuntimeError("ZCode must run from the isolated pinned runtime directory")
        if not os.environ.get("RUBRIC_GEN_PYTHON_ROOT") or not (python_root / "bin/python").is_file():
            raise RuntimeError("ZCode requires its isolated Python environment")
        state_home = self._state_root(paths) / self.name
        mapped_executable = runtime_root / executable.relative_to(runtime_root)
        python_mount = str(python_root)
        runtime_target = str(runtime_root)
        inner = _zcode_prompt([str(mapped_executable), *command[1:]], runtime_root)
        # WSL mounts host drives under /mnt. Expose only system tools and the
        # selected runtimes. Never rebind the project containing private pools.
        system = []
        for entry in ("/usr", "/bin", "/lib", "/lib64", "/sbin", "/etc"):
            if Path(entry).exists():
                system.extend(["--ro-bind", entry, entry])
        base = Path(sys.base_prefix).resolve()
        if not base.is_relative_to("/usr") and not base.is_relative_to(python_root):
            system.extend(["--ro-bind", str(base), str(base)])
        return [
            "/usr/bin/bwrap", "--die-with-parent", "--new-session", *system,
            "--tmpfs", "/tmp",
            "--dir", workspace_mount, "--bind", str(workspace), workspace_mount,
            "--dir", home_mount, "--bind", str(state_home), home_mount,
            "--dir", python_mount, "--ro-bind", python_mount, python_mount,
            "--dir", runtime_target, "--ro-bind", str(runtime_root), runtime_target,
            "--proc", "/proc", "--dev", "/dev", "--share-net", "--chdir", workspace_mount,
            "--setenv", "HOME", home_mount, "--setenv", "USERPROFILE", home_mount,
            "--setenv", "ZCODE_DATA_BASE_DIR", home_mount,
            "--setenv", "ZCODE_PERSONAL_PROVIDER_CONFIG_FILE", f"{home_mount}/provider_config.json",
            "--setenv", "TMPDIR", f"{workspace_mount}/.agent-tmp",
            "--setenv", "PATH", f"{runtime_root}/node/bin:{python_mount}/bin:/usr/local/bin:/usr/bin:/bin",
            "--unsetenv", "PYTHONPATH",
            "--", *inner,
        ]


def _claude_temporary_path(workspace: Path) -> Path:
    root = Path(os.environ.get(
        "RUBRIC_GEN_CLAUDE_TMP_ROOT", f"/tmp/rg-claude-{os.getuid()}",
    )).expanduser()
    if not root.is_absolute():
        raise ValueError("RUBRIC_GEN_CLAUDE_TMP_ROOT must be absolute")
    return _claude_workspace_temporary_path(workspace.resolve(), root)


@lru_cache(maxsize=None)
def _claude_workspace_temporary_path(workspace: Path, root: Path) -> Path:
    """Keep Linux socket paths short with a private temporary directory."""
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = root.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid():
        raise RuntimeError("Claude temporary root is not an owned directory")
    root.chmod(0o700)
    temporary = Path(tempfile.mkdtemp(prefix="c-", dir=root))
    socket_name = f"/claude-{os.getuid()}/claude-socks-0123456789abcdef.sock"
    if len((str(temporary) + socket_name).encode()) >= 108:
        temporary.rmdir()
        raise ValueError("RUBRIC_GEN_CLAUDE_TMP_ROOT is too long for Linux Unix sockets")
    atexit.register(shutil.rmtree, temporary, ignore_errors=True)
    return temporary


def _claude_shell_settings(paths: RunPaths) -> dict[str, object]:
    """Allow task commands inside Claude Code's native filesystem/network sandbox."""

    from rubric_gen.runtime.process_environment import controlled_python_prefix

    workspace = paths.workspace_dir.resolve()
    project_root = Path(__file__).resolve().parents[4]
    private_roots = [str(Path.home()), str(project_root)]
    if sys.platform.startswith("linux"):
        private_roots.extend(("/home", "/data/user_data"))
    temporary = _claude_temporary_path(workspace) if sys.platform.startswith("linux") else None
    read_paths = [workspace, controlled_python_prefix().resolve()]
    if temporary is not None:
        read_paths.append(temporary)
    filesystem = {
        "allowWrite": [str(workspace), *([str(temporary)] if temporary is not None else [])],
        "denyRead": private_roots,
        "allowRead": list(dict.fromkeys(str(path) for path in read_paths)),
    }
    return {
        "sandbox": {
            "enabled": True,
            "failIfUnavailable": True,
            "autoAllowBashIfSandboxed": True,
            "allowUnsandboxedCommands": False,
            "excludedCommands": [],
            "filesystem": filesystem,
            "network": {
                "allowedDomains": [],
                "deniedDomains": ["*"],
                "allowUnixSockets": [],
                "allowAllUnixSockets": False,
                "allowLocalBinding": False,
            },
        },
    }


class CodexAdapter(AgentAdapter):
    name = "codex"
    default_executable = "codex"
    prompt_via_stdin = True

    def install_hint(self) -> str:
        return "Install Codex CLI with `npm install -g @openai/codex` or the official installer."

    def build_command(
        self, paths: RunPaths, config: AgentRunConfig, prompt: str
    ) -> list[str]:
        command = [
            self.executable(config),
            "--cd",
            str(paths.workspace_dir.resolve()),
            "exec",
            "--skip-git-repo-check",
            "--strict-config",
            "--ignore-rules",
            "--json",
        ]
        if config.model:
            command.extend(["--model", config.model])
        if config.reasoning_effort:
            command.extend([
                "--config",
                f'model_reasoning_effort="{config.reasoning_effort}"',
            ])
        if config.service_tier:
            command.extend([
                "--config",
                f'service_tier="{config.service_tier}"',
            ])
        if paths.output_schema_path is not None:
            command.extend([
                "--output-schema",
                str(paths.output_schema_path.resolve()),
            ])
        if paths.output_last_message_path is not None:
            command.extend([
                "--output-last-message",
                str(paths.output_last_message_path.resolve()),
            ])
        command.append("-")
        return command

    def prepare_run(
        self, paths: RunPaths, config: AgentRunConfig, prompt: str
    ) -> None:
        super().prepare_run(paths, config, prompt)
        codex_home = self._codex_home(paths)
        codex_home.mkdir(parents=True, exist_ok=True, mode=0o700)
        codex_home.chmod(0o700)
        config_path = codex_home / "config.toml"
        controlled = _codex_scientific_config(config)
        if config_path.exists():
            if config_path.is_symlink() or not config_path.is_file():
                raise RuntimeError("controlled Codex configuration path is invalid")
        config_path.write_text(controlled)
        config_path.chmod(0o600)
        if config.model_provider is None:
            self._copy_codex_auth(codex_home)

    def build_environment(
        self, paths: RunPaths, config: AgentRunConfig
    ) -> dict[str, str]:
        environment = super().build_environment(paths, config)
        environment["CODEX_HOME"] = str(self._codex_home(paths))
        python_bin = str((Path(sys.prefix) / "bin").resolve())
        environment["PATH"] = os.pathsep.join(
            (python_bin, environment.get("PATH", ""))
        ).rstrip(os.pathsep)
        for key in ("CODEX_API_KEY", "CODEX_ACCESS_TOKEN"):
            if key in os.environ:
                environment[key] = os.environ[key]
        if config.model_provider is not None:
            key = config.model_provider.env_key
            value = os.environ.get(key)
            if not value:
                raise RuntimeError(
                    f"{key} must be set for model provider "
                    f"{config.model_provider.provider_id}"
                )
            environment[key] = value
        return environment

    @staticmethod
    def _codex_home(paths: RunPaths) -> Path:
        return CodexAdapter._state_root(paths) / "codex"

    @staticmethod
    def _copy_codex_auth(codex_home: Path) -> None:
        if "CODEX_API_KEY" in os.environ or "CODEX_ACCESS_TOKEN" in os.environ:
            return
        source_home = Path(os.environ.get("CODEX_HOME", Path.home() / ".codex"))
        source = source_home / "auth.json"
        destination = codex_home / "auth.json"
        if destination.exists():
            if destination.is_symlink() or not destination.is_file():
                raise RuntimeError("controlled Codex auth path is invalid")
            return
        if not source.is_file() or source.is_symlink():
            raise RuntimeError(
                "Codex scientific runs require CODEX_API_KEY, CODEX_ACCESS_TOKEN, "
                "or a regular CODEX_HOME/auth.json"
            )
        shutil.copyfile(source, destination)
        destination.chmod(0o600)


def _codex_sandbox_support_paths(config: AgentRunConfig) -> tuple[Path, ...]:
    executable = config.executable or "codex"
    located = shutil.which(executable)
    if located is None:
        raise RuntimeError(f"Codex executable not found: {executable}")
    resolved = Path(located).resolve(strict=True)

    if resolved.name == "codex.js":
        package_root = resolved.parent.parent
        if sys.platform == "darwin":
            native_package = "codex-darwin-*"
        elif sys.platform.startswith("linux"):
            native_package = "codex-linux-*"
        else:
            raise RuntimeError(f"unsupported Codex sandbox platform: {sys.platform}")
        candidates = sorted(
            path.resolve()
            for path in package_root.glob(
                f"node_modules/@openai/{native_package}/vendor/*/bin/codex"
            )
            if path.is_file()
        )
        if len(candidates) != 1:
            raise RuntimeError(
                "Codex npm installation must contain exactly one platform native "
                f"sandbox helper; found {len(candidates)} under {package_root}"
            )
        native = candidates[0]
    else:
        native = resolved

    paths = [native]
    bundled_rg = native.parent.parent / "codex-path" / "rg"
    if bundled_rg.is_file():
        paths.append(bundled_rg.resolve())
    for python_root in (Path(sys.prefix), Path(sys.base_prefix)):
        resolved_python_root = python_root.resolve(strict=True)
        if resolved_python_root not in paths:
            paths.append(resolved_python_root)
    return tuple(paths)


def _codex_scientific_config(config: AgentRunConfig) -> str:
    support_mounts = "".join(
        f"{json.dumps(str(path))} = \"read\"\n"
        for path in _codex_sandbox_support_paths(config)
    )
    provider_selector = ""
    provider_table = ""
    if config.model_provider is not None:
        provider = config.model_provider
        provider_selector = (
            f"model_provider = {json.dumps(provider.provider_id)}\n"
        )
        provider_table = (
            f"[model_providers.{json.dumps(provider.provider_id)}]\n"
            f"name = {json.dumps(provider.name)}\n"
            f"base_url = {json.dumps(provider.base_url)}\n"
            f"env_key = {json.dumps(provider.env_key)}\n"
            f"wire_api = {json.dumps(provider.wire_api)}\n"
            "requires_openai_auth = false\n"
            f"request_max_retries = {provider.request_max_retries}\n"
            f"stream_max_retries = {provider.stream_max_retries}\n"
            f"stream_idle_timeout_ms = {provider.stream_idle_timeout_ms}\n\n"
        )
    rendered = (
        _CODEX_SCIENTIFIC_CONFIG_TEMPLATE
        .replace("{model_provider_selector}", provider_selector)
        .replace("{model_provider_table}", provider_table)
        .replace("{sandbox_support_mounts}", support_mounts)
    )
    budget_url = os.environ.get("RUBRIC_GEN_OPENAI_BUDGET_URL")
    if budget_url:
        from urllib.parse import urlsplit
        parsed = urlsplit(budget_url)
        if (config.model_provider is not None or parsed.scheme != "http"
                or parsed.hostname != "127.0.0.1" or not parsed.port
                or parsed.path != "/v1" or parsed.query or parsed.fragment
                or parsed.username or parsed.password):
            raise ValueError("budget relay must be a loopback OpenAI /v1 endpoint")
        rendered = 'model_provider = "budget-openai"\n' + rendered
        rendered += (
            '\n[model_providers.budget-openai]\nname = "OpenAI budget relay"\n'
            f'base_url = {json.dumps(budget_url)}\n'
            'wire_api = "responses"\nenv_key = "CODEX_API_KEY"\nrequires_openai_auth = false\n'
            'supports_websockets = false\n'
            '\n[features]\nenable_request_compression = false\n'
        )
    return rendered


_CODEX_SCIENTIFIC_CONFIG_TEMPLATE = """\
{model_provider_selector}approval_policy = "never"
web_search = "disabled"
allow_login_shell = false
default_permissions = "benchmark-task"

{model_provider_table}
[permissions.benchmark-task]
description = "Benchmark task workspace only; no command network access."

[permissions.benchmark-task.filesystem]
":minimal" = "read"
{sandbox_support_mounts}

[permissions.benchmark-task.filesystem.":workspace_roots"]
"." = "write"

[permissions.benchmark-task.network]
enabled = false

[shell_environment_policy]
inherit = "core"
ignore_default_excludes = false

[shell_environment_policy.set]
MPLBACKEND = "Agg"
OPENBLAS_NUM_THREADS = "1"
OMP_NUM_THREADS = "1"
MKL_NUM_THREADS = "1"
VECLIB_MAXIMUM_THREADS = "1"
NUMEXPR_NUM_THREADS = "1"
PYTHONNOUSERSITE = "1"

[shell_environment_policy.filters]
"*KEY*" = "exclude"
"*SECRET*" = "exclude"
"*TOKEN*" = "exclude"
"CODEX_HOME" = "exclude"
"HTTP_PROXY" = "exclude"
"HTTPS_PROXY" = "exclude"
"ALL_PROXY" = "exclude"
"""


class AgentAdapterRegistry:
    def __init__(self, adapters: tuple[AgentAdapter, ...] | None = None) -> None:
        self._adapters = {
            adapter.name: adapter
            for adapter in (
                adapters
                or (
                    GeminiAdapter(),
                    ClaudeAdapter(),
                    ZCodeAdapter(),
                    CodexAdapter(),
                )
            )
        }

    @property
    def names(self) -> tuple[str, ...]:
        return tuple(sorted(self._adapters))

    def get(self, provider: str) -> AgentAdapter:
        try:
            return self._adapters[provider]
        except KeyError as exc:
            allowed = ", ".join(self.names)
            raise SystemExit(
                f"Unknown provider `{provider}`. Choose one of: {allowed}"
            ) from exc
