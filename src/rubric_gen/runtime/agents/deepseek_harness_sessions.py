"""Persistent native DeepSeek Harness sessions with isolated task shells.

The experiment owner injects the metered SDK bridge. The native Harness owns
the model/tool loop and its conversation store; this driver supplies the normal
benchmark session contract, shell policy, and evidence journal.
"""
from __future__ import annotations

import fcntl
import json
import math
import mimetypes
import os
from pathlib import Path
import re
import shutil
import stat
import sys
import threading
import time
from typing import Any, Callable
import uuid

from rubric_gen.artifacts.serialization import write_json_atomic
from rubric_gen.runtime.agents.adapters import sanitized_agent_environment
from rubric_gen.runtime.agents.contracts import SessionContract
from rubric_gen.runtime.agents.mini_swe_sessions import MiniSweEnvironment, workspace_generated_bytes
from rubric_gen.runtime.agents.models import AgentRunConfig
from rubric_gen.runtime.agents.sessions import SessionTurnResult
from rubric_gen.runtime.process_environment import controlled_process_environment


FRAMEWORK = "deepseek-harness"
FRAMEWORK_VERSION = "0.2.1rc2"
FILE_LIMIT = 64 * 1024**2
WORKSPACE_LIMIT = 256 * 1024**2
BridgeFactory = Callable[..., Any]
_bridge_factory: BridgeFactory | None = None


def set_bridge_factory(factory: BridgeFactory) -> None:
    """Register the owner's native SDK bridge and shared metered relay."""
    global _bridge_factory
    _bridge_factory = factory


def _rejected_handoff_token_limit(status: dict, reason: dict) -> bool:
    error = reason.get("error") or {}
    message = error.get("message")
    if not isinstance(message, str) or not message.startswith("400: "):
        return False
    try:
        rejection = json.loads(message.removeprefix("400: "))
    except ValueError:
        return False
    return (
        status.get("model") == "deepseek/deepseek-v4.1-flash-1017"
        and status.get("call_numbers") == []
        and status.get("cost_usd") == 0
        and status.get("pending_reserve_usd") == 0
        and status.get("unknown_reserve_usd") == 0
        and status.get("output_errors") == []
        and status.get("exit_code") == 1
        and reason.get("kind") == "error"
        and error.get("code") == "INVALID_REQUEST"
        and rejection == {
            "type": "InvalidRelayRequest",
            "message": "Harness completion token limit must be between1and16384",
        }
    )


def _workspace_error_is_repaired(status: dict, workspace: Path) -> bool:
    from rubric_gen.submission_revision.model_handoff import TARGET_MODEL

    return (
        status.get("model") == TARGET_MODEL
        and status.get("error") == "RuntimeError: Generated workspace exceeds the 256 MiB limit"
        and workspace_generated_bytes(workspace) <= WORKSPACE_LIMIT
    )


def _disposed_observer_tail(status: dict, native: dict, events: list, *, workspace_repaired=False) -> list:
    from rubric_gen.submission_revision.model_handoff import SOURCE_MODEL

    if (
        (status.get("model") != SOURCE_MODEL and not workspace_repaired)
        or status.get("exit_code") != 1
        or status.get("native_finish_reason") is not None
        or status.get("pending_reserve_usd") != 0
        or status.get("unknown_reserve_usd") != 0
        or status.get("timed_out")
        or not events
        or events[-1].get("type") != "tool/result"
    ):
        return []
    last_observed = events[-1]["seq"]
    sequence = sorted(number for number in native if number > last_observed)
    if sequence != list(range(last_observed + 1, last_observed + 6)):
        return []
    tail = [native[number] for number in sequence]
    if [event["type"] for event in tail] != [
        "step/end", "step/start", "assistant/attempt", "step/end", "turn/end",
    ]:
        return []
    if tail[-1]["data"].get("reason") != {"kind": "aborted", "reason": {"kind": "disposed"}}:
        return []
    return tail


def _append(path: Path, record: dict[str, Any]) -> None:
    with path.open("a") as handle:
        handle.write(json.dumps(record, ensure_ascii=False) + "\n")


def _session_id(value: object) -> str:
    # These are the SDK's own start_session() identifiers, not Mini UUIDs.
    if not isinstance(value, str) or not re.fullmatch(r"session-[0-9a-f]{32}", value):
        raise ValueError("DeepSeek Harness requires its native session identifier")
    return value


class DeepSeekHarnessTaskSandbox:
    """Prepare the existing command-only filesystem/network policy for DSH.

    Only the filesystem policy helpers are reused from the earlier integration.
    No mini-SWE parser, agent, environment execution, or session is involved.
    The SDK bridge launches native persistent Bash through this policy, a clean
    environment, and the inherited per-file ceiling.
    """

    def __init__(self, workspace: Path, turn_dir: Path):
        if sys.platform != "darwin" and not sys.platform.startswith("linux"):
            raise RuntimeError("DeepSeek Harness task shells require Linux or macOS")
        self.workspace = workspace.resolve(strict=True)
        self.turn_dir = turn_dir.resolve(strict=True)
        self.data = (self.workspace / "data").resolve(strict=True)
        temporary = self.workspace / ".agent-tmp"
        if os.path.lexists(temporary) and (temporary.is_symlink() or not temporary.is_dir()):
            raise ValueError("Task temporary path must be a regular directory")
        temporary.mkdir(exist_ok=True)
        self.environment = controlled_process_environment(sanitized_agent_environment())
        for name in tuple(self.environment):
            if name.upper() in {"HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY"}:
                self.environment.pop(name)
        self.environment.update(
            HOME=str(temporary), TMPDIR=str(temporary),
            MPLCONFIGDIR=str(temporary / "matplotlib"),
            XDG_CACHE_HOME=str(temporary / "cache"), NO_COLOR="1",
        )
        if sys.platform.startswith("linux"):
            self._bwrap = shutil.which("bwrap")
            if self._bwrap is None:
                raise RuntimeError("DeepSeek Harness Linux task shells require bubblewrap (bwrap)")
            # Reuse only the existing filesystem/network argument builder. The
            # native Harness still owns Bash, its PTY, tool loop and session.
            command = MiniSweEnvironment._command(self, "", self.workspace)
            shell = ["/bin/bash", "--noprofile", "--norc", "-c", ""]
            if command[-len(shell):] != shell:
                raise RuntimeError("Linux task-shell policy has an unexpected command suffix")
            self.profile_path = self.turn_dir / "deepseek-task-shell.json"
            write_json_atomic(self.profile_path, {
                "backend": "linux-bubblewrap", "workspace": str(self.workspace),
                "command_prefix": command[:-len(shell)],
            })
        else:
            self.profile_path = self.turn_dir / "deepseek-task-shell.sb"
            profile = MiniSweEnvironment._mac_profile(self)
            # openpyxl initializes stdlib MIME mappings while importing. macOS
            # keeps the Apache mapping outside the runtime roots; expose only
            # its exact immutable system file, never the containing directory.
            for path in _system_mime_files():
                profile += "(allow file-read-data (literal " + json.dumps(str(path)) + "))\n"
            self.profile_path.write_text(profile)

    def _runtime_roots(self):
        return MiniSweEnvironment._runtime_roots(self)

    def workspace_bytes(self) -> int:
        return MiniSweEnvironment._workspace_bytes(self)

    def check_workspace(self) -> None:
        if self.workspace_bytes() > WORKSPACE_LIMIT:
            raise RuntimeError("Generated workspace exceeds the 256 MiB limit")


def _system_mime_files() -> list[Path]:
    """Resolve existing root-owned MIME mappings needing a narrow macOS grant."""
    paths = set()
    for filename in mimetypes.knownfiles:
        try:
            path = Path(filename).resolve(strict=True)
            metadata = path.stat()
        except OSError:
            continue
        if (path.is_relative_to(Path("/private/etc"))
                and stat.S_ISREG(metadata.st_mode) and metadata.st_uid == 0
                and not metadata.st_mode & (stat.S_IWGRP | stat.S_IWOTH)):
            paths.add(path)
    return sorted(paths)


class DeepSeekHarnessSessionDriver:
    """One genuine native Harness conversation per revision assignment."""

    def __init__(
        self, config: AgentRunConfig, *, contract: SessionContract,
        bridge_factory: BridgeFactory | None = None,
        sandbox_factory: Callable = DeepSeekHarnessTaskSandbox,
    ):
        if config.provider != "deepseek_harness" or not config.model:
            raise ValueError("DeepSeekHarnessSessionDriver requires an explicit deepseek_harness model")
        if config.reasoning_effort != "low":
            raise ValueError("DeepSeek Harness solver and sidecar sessions require low effort")
        self.config, self.contract = config, contract
        self.bridge_factory = bridge_factory or _bridge_factory
        if self.bridge_factory is None:
            raise RuntimeError("No metered native DeepSeek Harness bridge is registered")
        self.sandbox_factory = sandbox_factory
        self._closed = False
        self._session_id: str | None = None
        self._bridge = None
        self.model_handoff = None

    def discard_context(self) -> None:
        self._session_id = None

    def close(self) -> None:
        self._closed = True
        if self._bridge is not None:
            self._bridge.close()

    def start(self, workspace, prompt, turn_dir, *, on_session_id=None):
        if self._session_id is not None:
            raise RuntimeError("DeepSeek Harness driver already owns a session")
        return self._turn(Path(workspace), prompt, Path(turn_dir), None,
                          on_session_id=on_session_id)

    def resume(self, workspace, prompt, turn_dir, session_id):
        session_id = _session_id(session_id)
        if self._session_id not in {None, session_id}:
            raise ValueError("DeepSeek Harness driver owns another session")
        return self._turn(Path(workspace), prompt, Path(turn_dir), session_id)

    def _settled_turn_accounting(self, workspace, turn_dir, session_id, home, saved, status):
        hook = getattr(self.bridge_factory,'settled_turn_accounting',None)
        if not callable(hook):
            return None
        value = hook(workspace=workspace,turn_dir=turn_dir,session_id=session_id,
                     native_session_home=home,saved=saved,status=status)
        if value is not None and (not isinstance(value,dict)
                or value.get('kind')!='settled_native_sdk_idle_timeout'
                or value.get('cost_source')!='reported_phala_usage'):
            raise RuntimeError('Native timeout accounting hook returned unsupported evidence')
        return value

    @staticmethod
    def _settled_views(saved,status,settled):
        saved = {**saved,**settled}
        status = {**status,**{output:saved[source] for source,output in (
            ('turn_cost_usd','cost_usd'),('turn_model_calls','model_calls'),
            ('turn_call_numbers','call_numbers'),('cumulative_session_cost_usd','cumulative_session_cost_usd'),
            ('turn_unknown_reserve_usd','unknown_reserve_usd'),('turn_pending_reserve_usd','pending_reserve_usd'))}}
        return saved,status

    @staticmethod
    def _closed_transport_error(status,reason):
        """The pinned SDK's observed closed transport error, not a model result."""
        return (reason=={'kind':'error','error':{'message':'terminated','code':'TRANSPORT'}}
                and status.get('status')=='failed'
                and type(status.get('exit_code')) is int and status['exit_code']==1
                and status.get('exit_status')=='error'
                and status.get('native_finish_reason')=='error'
                and status.get('error') is None and status.get('timed_out') is False
                and status.get('output_errors')==[])

    def _source_proved_upstream_502(self,workspace,turn_dir,session_id,home,saved,status,reason):
        """Qualify one captured native error only with private source evidence."""
        if (reason!={'kind':'error','error':{'message':
                'Phala native-tool transport failed: PhalaProviderError; reserve retained',
                'code':'PI_AI_ERROR'}} or status.get('status')!='failed'
                or type(status.get('exit_code')) is not int or status['exit_code']!=1
                or status.get('exit_status')!='error' or status.get('native_finish_reason')!='error'
                or status.get('error') is not None or status.get('timed_out') is not False
                or status.get('output_errors')!=[] or self.contract.output_errors(workspace)):
            return None
        hook=getattr(self.bridge_factory,'closed_upstream_502',None)
        if not callable(hook):
            return None
        proof=hook(workspace=workspace,turn_dir=turn_dir,session_id=session_id,
                   native_session_home=home,saved=saved,status=status)
        if proof is None:
            return None
        numbers=status.get('call_numbers') or []
        expected={'kind':'settled_upstream_sse_502','session_id':session_id,
                  'native_session_home':str(home),'workspace':str(workspace),
                  'turn_dir':str(turn_dir),'model':self.config.model,
                  'call_numbers':numbers,'call_number':numbers[-1] if numbers else None,
                  'unknown_reserve_usd':status.get('unknown_reserve_usd')}
        if not isinstance(proof,dict) or any(proof.get(k)!=v for k,v in expected.items()):
            raise RuntimeError('Native upstream502 source proof differs from this checkpoint')
        return proof

    def _source_proved_read_timeout(self,workspace,turn_dir,session_id,home,saved,status,reason):
        """Distinguish the captured httpx failure from SDK and wall timeouts."""
        if (reason!={'kind':'error','error':{'message':
                'Phala native-tool transport failed: ReadTimeout; reserve retained','code':'TIMEOUT'}}
                or status.get('status')!='failed' or type(status.get('exit_code')) is not int
                or status['exit_code']!=1 or status.get('exit_status')!='error'
                or status.get('native_finish_reason')!='error' or status.get('error') is not None
                or status.get('timed_out') is not False or status.get('output_errors')!=[]
                or self.contract.output_errors(workspace)):
            return None
        hook=getattr(self.bridge_factory,'closed_read_timeout',None)
        if not callable(hook):return None
        proof=hook(workspace=workspace,turn_dir=turn_dir,session_id=session_id,
                   native_session_home=home,saved=saved,status=status)
        if proof is None:return None
        numbers=status.get('call_numbers') or []
        expected={'kind':'settled_httpx_read_timeout','session_id':session_id,
                  'native_session_home':str(home),'workspace':str(workspace),
                  'turn_dir':str(turn_dir),'model':self.config.model,
                  'call_numbers':numbers,'call_number':numbers[-1] if numbers else None,
                  'unknown_reserve_usd':status.get('unknown_reserve_usd')}
        if not isinstance(proof,dict) or any(proof.get(k)!=v for k,v in expected.items()):
            raise RuntimeError('Native ReadTimeout source proof differs from this checkpoint')
        return proof

    def validate_interrupted_turn(self, workspace, turn_dir, session_id, status):
        """Attest a stopped native turn without starting a runtime or model call.

        The owner has already drained accepted requests. A prior failed wire
        attempt can retain its unknown reserve when a later known response was
        accepted. An unknown last response needs either the exact closed
        TRANSPORT boundary or separately source-proved upstream SSE502/ReadTimeout.
        """
        session_id = _session_id(session_id)
        workspace, turn_dir = Path(workspace).resolve(strict=True), Path(turn_dir).resolve(strict=True)
        state_root = workspace.parent / '.agent-state/deepseek-harness'
        def fail(message):
            raise RuntimeError('Native DeepSeek Harness recovery: ' + message)
        def read(path):
            if path.is_symlink() or not path.is_file():
                fail('missing or invalid evidence: ' + str(path))
            try:
                value = json.loads(path.read_text())
            except (OSError, ValueError) as error:
                fail('corrupt evidence: ' + str(path))
            if not isinstance(value, dict):
                fail('invalid evidence object: ' + str(path))
            return value
        saved = read(state_root / (session_id + '.json'))
        identity = {'provider': 'deepseek_harness', 'framework': FRAMEWORK,
                    'framework_version': FRAMEWORK_VERSION, 'session_id': session_id,
                    'workspace': str(workspace), 'model': self.config.model,
                    'reasoning_effort': self.config.reasoning_effort, 'turn_dir': str(turn_dir)}
        if any(saved.get(k) != v or status.get(k) != v for k,v in identity.items()):
            fail('status/session/workspace identity differs')
        home = Path(saved.get('native_session_home', ''))
        if (not home.is_absolute() or home.is_symlink() or not home.is_dir()
                or not home.resolve().is_relative_to(state_root.resolve())
                or status.get('native_session_home') != str(home)):
            fail('native session home is missing or differs')
        settled = self._settled_turn_accounting(workspace,turn_dir,session_id,home,saved,status)
        if settled is not None:
            saved,status = self._settled_views(saved,status,settled)
        for key in ('turn_cost_usd', 'turn_model_calls', 'turn_call_numbers',
                    'cumulative_session_cost_usd', 'turn_pending_reserve_usd', 'turn_unknown_reserve_usd'):
            corresponding = {'turn_cost_usd':'cost_usd', 'turn_model_calls':'model_calls',
                             'turn_call_numbers':'call_numbers', 'turn_pending_reserve_usd':'pending_reserve_usd',
                             'turn_unknown_reserve_usd':'unknown_reserve_usd'}.get(key,key)
            if saved.get(key) != status.get(corresponding):
                fail('saved native accounting differs from the final status')
        if status.get('cost_source') != 'reported_phala_usage':
            fail('actual metered accounting is missing')
        for field in ('cost_usd','cumulative_session_cost_usd','pending_reserve_usd','unknown_reserve_usd'):
            value = status.get(field)
            if isinstance(value,bool) or not isinstance(value,(int,float)) or not math.isfinite(value) or value<0:
                fail('metered amounts are missing or invalid')
        if status.get('pending_reserve_usd') != 0:
            fail('accepted model calls are still pending')
        numbers = status.get('call_numbers')
        if (not isinstance(numbers,list) or any(type(n) is not int or n<1 for n in numbers)
                or len(numbers)!=len(set(numbers)) or status.get('model_calls')!=len(numbers)):
            fail('metered call identities are invalid')
        journal_path = home / 'phala-admissions.jsonl'
        try:
            journal = [json.loads(line) for line in journal_path.read_text().splitlines() if line]
        except (OSError,ValueError):
            fail('native admission journal is missing or corrupt')
        attributed = [row.get('call_number') for row in journal if row.get('turn_dir')==str(turn_dir)]
        if attributed != numbers:
            fail('native admission journal differs from this turn accounting')
        known, missing, fees = [], [], 0.0
        source_numbers = ()
        if self.model_handoff is not None:
            from rubric_gen.submission_revision.model_handoff import SOURCE_MODEL

            source = self.model_handoff.source_turn(turn_dir)
            if source is not None:
                source_numbers = tuple(source["call_numbers"])
                if tuple(numbers[:len(source_numbers)]) != source_numbers:
                    fail("metered source calls changed across the model handoff")
        for number in numbers:
            receipt_path = turn_dir / f'phala-receipt-{number:06d}.json'
            if not receipt_path.exists():
                missing.append(number)
                continue
            receipt = read(receipt_path)
            response = read(turn_dir / f'response-call-{number:06d}.json')
            charge = receipt.get('cost_usd')
            expected_model = SOURCE_MODEL if number in source_numbers else self.config.model
            if (receipt.get('call_number')!=number or receipt.get('response_id')!=response.get('id')
                    or response.get('model')!=expected_model or receipt.get('usage')!=response.get('usage')
                    or isinstance(charge,bool) or not isinstance(charge,(int,float))
                    or not math.isfinite(charge) or charge<0):
                fail('accepted response and its paid receipt differ')
            known.append(number)
            fees += charge
        if missing and not status.get('unknown_reserve_usd',0)>0:
            fail('a last/unfinished accepted response lacks a completed receipt; preserve its reserve')
        unknown_last=bool(missing and (not known or max(missing)>max(known)))
        if not isinstance(status.get('cost_usd'),(int,float)) or abs(status['cost_usd']-fees)>1e-10:
            fail('known paid receipts differ from the reported turn cost')
        native_files = list((home/'sessions').glob('*/'+session_id+'/session.v4.jsonl'))
        if len(native_files)!=1 or native_files[0].is_symlink():
            fail('exact persisted native session is missing or ambiguous')
        native_path = native_files[0]
        if not native_path.resolve().is_relative_to(home.resolve()):
            fail('native session escapes its saved home')
        try:
            with native_path.open() as stream:
                header = json.loads(next(stream))
                native = {row['seq']:row for line in stream if (row:=json.loads(line)).get('seq') is not None}
            raw = [json.loads(line) for line in (turn_dir/'deepseek-native-notifications.jsonl').read_text().splitlines()]
            canonical = [json.loads(line) for line in (turn_dir/'trajectory.stream.jsonl').read_text().splitlines()]
        except (OSError,ValueError,KeyError,StopIteration):
            fail('persisted native session or canonical trace is corrupt')
        if header.get('type')!='session' or header.get('version')!=4 or header.get('id')!=session_id or header.get('cwd')!=str(workspace):
            fail('native session header differs from the checkpoint')
        projected = [row.get('notification') for row in canonical if row.get('type')=='deepseek_harness.notification']
        if projected!=raw:
            fail('raw and canonical native notifications differ')
        events = []
        for notification in raw:
            if notification.get('method')!='session.event':
                continue
            payload = notification.get('payload') or {}
            event = payload.get('event') or {}
            if payload.get('sessionId')!=session_id or native.get(event.get('seq'))!=event:
                fail('canonical notification is absent from the actual native session')
            events.append(event)
        observer_tail = (
            _disposed_observer_tail(
                status, native, events, workspace_repaired=_workspace_error_is_repaired(status, workspace),
            )
            if self.model_handoff is not None else []
        )
        events.extend(observer_tail)
        opened, ends, commands, expected_commands = set(), [], {}, []
        for event in events:
            data = event.get('data') or {}
            if event['type']=='tool/call':
                identifier = data.get('callId')
                try:
                    arguments = json.loads(data['arguments']) if isinstance(data.get('arguments'),str) else data.get('arguments')
                except ValueError:
                    arguments = None
                command = arguments.get('command') if isinstance(arguments,dict) else None
                if data.get('name')!='bash' or not isinstance(identifier,str):
                    fail('accepted native command identity is invalid')
                opened.add(identifier)
                commands[identifier] = command
                expected_commands.append(('item.started',identifier,command,None,None))
            elif event['type']=='tool/result':
                message = data.get('message') or {}
                call_id = message.get('toolCallId')
                if call_id not in opened:
                    fail('native tool result lacks its accepted command')
                opened.remove(call_id)
                output = ''.join(part.get('text','') for part in message.get('content') or [] if part.get('type')=='text')
                marker = re.search(r'\[Command finished with exit code (-?\d+)\]\s*$',output)
                if not isinstance(commands[call_id],str):
                    # The SDK can reject a malformed model tool call before
                    # executing Bash, then let the model correct it. Preserve
                    # that real failed projection, including command=None and
                    # exit=None; a generic shell failure is not this proof.
                    rejected = data.get('error') or {}
                    if (message.get('isError') is not True or rejected.get('name')!='ToolArgsError'
                            or rejected.get('code')!='INVALID_ARGS' or marker is not None):
                        fail('invalid native command lacks a proved argument rejection')
                expected_commands.append(('item.completed',call_id,commands[call_id],int(marker.group(1)) if marker else None,output))
            elif event['type']=='turn/end':
                ends.append(event)
        if opened or not ends:
            fail('native tool work or its terminal boundary is incomplete')
        observed_commands = [(row.get('type'),item.get('id'),item.get('command'),item.get('exit_code'),item.get('aggregated_output'))
                             for row in canonical if (item:=row.get('item') or {}).get('type')=='command_execution']
        if observed_commands!=expected_commands:
            fail('canonical commands, outputs or exit codes differ from native evidence')
        latest = max((row for row in native.values() if row.get('type')=='turn/end'),
                     key=lambda row:row['seq'], default=None)
        if latest!=ends[-1] or any(row.get('type')=='turn/start' and row['seq']>latest['seq']
                                  for row in native.values()):
            fail('saved native session advanced beyond the canonical checkpoint')
        reason = ends[-1]['data'].get('reason') or {}
        completed = (status.get('exit_code')==0 and status.get('exit_status')=='Submitted'
                     and status.get('native_finish_reason')=='completed' and reason.get('kind')=='completed')
        stopped = (reason.get('kind')=='error' and (reason.get('error') or {}).get('message')
                   =='Owner stopped new admissions; accepted calls remain intact')
        settled_timeout = (settled is not None and reason.get('kind')=='error'
                           and (reason.get('error') or {}).get('code')=='TIMEOUT'
                           and (reason.get('error') or {}).get('message')
                           ==f"pi-ai stream idle timeout after {settled['native_timeout_ms']}ms")
        transport_stopped=(self._closed_transport_error(status,reason)
                           and not self.contract.output_errors(workspace))
        upstream_502=self._source_proved_upstream_502(workspace,turn_dir,session_id,home,saved,status,reason)
        read_timeout=self._source_proved_read_timeout(workspace,turn_dir,session_id,home,saved,status,reason)
        token_rejected = (
            self.model_handoff is not None
            and not expected_commands
            and _rejected_handoff_token_limit(status, reason)
            and not self.contract.output_errors(workspace)
        )
        if unknown_last and not (transport_stopped or upstream_502 or read_timeout):
            fail('a last/unfinished accepted response lacks a completed receipt; preserve its reserve')
        if status.get('timed_out') or (completed and status.get('output_errors')) or not (completed or stopped or settled_timeout or transport_stopped or upstream_502 or read_timeout or token_rejected or observer_tail):
            fail('this is not a proved local admission stop or completed native turn')
        if saved.get('status') != ('completed' if completed else 'failed'):
            fail('native checkpoint was not finalized at this boundary')
        proof = {'completed':completed, 'session_id':session_id, 'native_session_home':str(home),
                 'call_numbers':numbers, 'unknown_reserve_usd':status.get('unknown_reserve_usd',0)}
        if observer_tail:
            proof["disposed_observer_tail"] = observer_tail
        return proof

    def _turn(self, workspace, prompt, turn_dir, session_id, *, on_session_id=None):
        if self._closed:
            raise RuntimeError("DeepSeek Harness session driver is closed")
        workspace = workspace.resolve(strict=True)
        state_root = workspace.parent / ".agent-state" / "deepseek-harness"
        state_root.mkdir(parents=True, exist_ok=True, mode=0o700)
        resumed = session_id is not None
        saved = None
        settled = None
        historical = self
        if resumed:
            state_path = state_root / (session_id + ".json")
            if not state_path.is_file():
                raise RuntimeError("Native DeepSeek Harness session checkpoint is missing")
            saved = json.loads(state_path.read_text())
            accepted_model = saved.get("model") == self.config.model
            if not accepted_model and self.model_handoff is not None:
                from copy import copy
                from dataclasses import replace
                from rubric_gen.submission_revision.model_handoff import SOURCE_MODEL, TARGET_MODEL

                accepted_model = self.config.model == TARGET_MODEL and self.model_handoff.permits_solver_resume(
                    saved, turn_dir.resolve(),
                )
                if accepted_model:
                    historical = copy(self)
                    historical.config = replace(self.config, model=SOURCE_MODEL)
            if (saved.get("framework") != FRAMEWORK
                    or saved.get("framework_version") != FRAMEWORK_VERSION
                    or saved.get("session_id") != session_id
                    or saved.get("workspace") != str(workspace)
                    or not accepted_model
                    or saved.get("reasoning_effort") != self.config.reasoning_effort):
                raise ValueError("Native DeepSeek Harness session provenance changed")
            home = Path(saved["native_session_home"]).resolve(strict=True)
            if not home.is_relative_to(state_root.resolve()):
                raise ValueError("Native DeepSeek Harness home is outside its session state")
            prior_status_path = turn_dir/'status.json'
            if saved.get('turn_dir')==str(turn_dir.resolve()) and prior_status_path.is_file():
                prior_status = json.loads(prior_status_path.read_text())
                settled = historical._settled_turn_accounting(workspace,turn_dir.resolve(),session_id,home,saved,prior_status)
                if settled is not None:
                    historical.validate_interrupted_turn(workspace,turn_dir,session_id,prior_status)
                    archive = turn_dir/'accounting-settlements'/uuid.uuid4().hex
                    archive.mkdir(parents=True)
                    for source,name in ((state_path,'original-session-checkpoint.json'),
                                        (prior_status_path,'original-status.json'),
                                        (turn_dir/'trajectory.stream.jsonl','original-trajectory.stream.jsonl'),
                                        (turn_dir/'deepseek-native-notifications.jsonl','original-native-notifications.jsonl')):
                        shutil.copyfile(source,archive/name)
                    native = next((home/'sessions').glob('*/'+session_id+'/session.v4.jsonl'))
                    shutil.copyfile(native,archive/'original-native-session.v4.jsonl')
                    write_json_atomic(archive/'settled-accounting.json',settled)
                    saved,_ = self._settled_views(saved,prior_status,settled)
        else:
            home = state_root / ("home-" + uuid.uuid4().hex)
            home.mkdir(mode=0o700)
            state_path = None

        # The native store, rather than copied messages, owns recovery.
        with (home / ".benchmark-owner.lock").open("a") as lease:
            fcntl.flock(lease, fcntl.LOCK_EX | fcntl.LOCK_NB)
            if resumed and saved.get('turn_dir')==str(turn_dir.resolve()):
                prior_status_path=turn_dir/'status.json'
                native_notifications=turn_dir/'deepseek-native-notifications.jsonl'
                if prior_status_path.is_file() and native_notifications.is_file():
                    prior_status=json.loads(prior_status_path.read_text())
                    notifications=[json.loads(line) for line in native_notifications.read_text().splitlines()]
                    ends=[row['payload']['event'] for row in notifications
                          if row.get('payload',{}).get('sessionId')==session_id
                          and row.get('payload',{}).get('event',{}).get('type')=='turn/end']
                    upstream_502=(historical._source_proved_upstream_502(workspace,turn_dir.resolve(),session_id,home,
                        saved,prior_status,ends[-1]['data'].get('reason')) if ends else None)
                    read_timeout=(historical._source_proved_read_timeout(workspace,turn_dir.resolve(),session_id,home,
                        saved,prior_status,ends[-1]['data'].get('reason')) if ends else None)
                    token_rejected = (
                        ends and self.model_handoff is not None
                        and _rejected_handoff_token_limit(prior_status, ends[-1]['data'].get('reason') or {})
                    )
                    repaired_workspace = (
                        self.model_handoff is not None and _workspace_error_is_repaired(prior_status, workspace)
                    )
                    if repaired_workspace or (
                        ends and (self._closed_transport_error(prior_status,ends[-1]['data'].get('reason'))
                                  or upstream_502 or read_timeout or token_rejected)
                    ):
                        proof = historical.validate_interrupted_turn(workspace,turn_dir,session_id,prior_status)
                        archive=turn_dir/'native-interruption-archives'/uuid.uuid4().hex
                        archive.mkdir(parents=True)
                        for source,name in ((state_path,'original-session-checkpoint.json'),
                                            (prior_status_path,'original-status.json'),
                                            (turn_dir/'trajectory.stream.jsonl','original-trajectory.stream.jsonl'),
                                            (native_notifications,'original-native-notifications.jsonl')):
                            shutil.copyfile(source,archive/name)
                        native=next((home/'sessions').glob('*/'+session_id+'/session.v4.jsonl'))
                        shutil.copyfile(native,archive/'original-native-session.v4.jsonl')
                        for name in ('native-model-request-count.json','metered-admissions.json','bridge-session.json'):
                            source=turn_dir/name
                            if source.is_file():shutil.copyfile(source,archive/('original-'+name))
                        if upstream_502 is not None:
                            write_json_atomic(archive/'source-upstream502-proof.json',upstream_502)
                        if read_timeout is not None:
                            write_json_atomic(archive/'source-readtimeout-proof.json',read_timeout)
                        if "disposed_observer_tail" in proof:
                            write_json_atomic(archive/"disposed-observer-tail.json", proof["disposed_observer_tail"])
            turn_dir.mkdir(parents=True, exist_ok=True)
            turn_dir = turn_dir.resolve(strict=True)
            (turn_dir / "prompt.txt").write_text(prompt)
            stream = turn_dir / "trajectory.stream.jsonl"
            raw = turn_dir / "deepseek-native-notifications.jsonl"
            sandbox = self.sandbox_factory(workspace, turn_dir)
            sandbox.check_workspace()
            bridge_options = dict(
                workspace=workspace, turn_dir=turn_dir, dsh_home=home,
                session_id=session_id, config=self.config,
                sandbox_profile=sandbox.profile_path, environment=sandbox.environment,
                file_limit_bytes=FILE_LIMIT,
            )
            if settled is not None:
                bridge_options['accounting_baseline'] = saved
            bridge = self.bridge_factory(**bridge_options)
            self._bridge = bridge
            result = None
            error = None
            timed_out = threading.Event()
            prior_session_cost = saved.get("cumulative_session_cost_usd") if saved else 0.0
            same_turn = saved is not None and saved.get("turn_dir") == str(turn_dir)
            prior_turn_cost = saved.get("turn_cost_usd") if same_turn else 0.0
            prior_turn_calls = saved.get("turn_model_calls") if same_turn else 0
            prior_numbers = saved.get("session_call_numbers", []) if saved else []
            turn_numbers = saved.get("turn_call_numbers", []) if same_turn else []
            accounting_state = {
                "cumulative_session_cost_usd": prior_session_cost,
                "turn_cost_usd": prior_turn_cost,
                "turn_model_calls": prior_turn_calls,
                "session_call_numbers": prior_numbers,
                "turn_call_numbers": turn_numbers,
                "turn_unknown_reserve_usd": saved.get("turn_unknown_reserve_usd", 0.0) if same_turn else 0.0,
                "turn_pending_reserve_usd": saved.get("turn_pending_reserve_usd", 0.0) if same_turn else 0.0,
            }

            def metadata(status: str) -> dict[str, Any]:
                return {
                    "provider": "deepseek_harness", "framework": FRAMEWORK,
                    "framework_version": FRAMEWORK_VERSION,
                    "session_id": session_id, "workspace": str(workspace),
                    "native_session_home": str(home), "model": self.config.model,
                    "reasoning_effort": self.config.reasoning_effort,
                    "turn_dir": str(turn_dir), "status": status,
                    "updated_epoch": time.time(),
                    **accounting_state,
                }

            def receive(notification: dict[str, Any]) -> None:
                _append(raw, notification)
                _append(stream, {"type": "deepseek_harness.notification", "notification": notification})
                for event in bridge.trajectory_events(notification):
                    _append(stream, event)
                payload = notification.get("payload") or {}
                native_event = payload.get("event") or {}
                if native_event.get("type") == "tool/result":
                    sandbox.check_workspace()

            def timeout() -> None:
                timed_out.set()
                bridge.close()

            timer = threading.Timer(self.config.timeout_seconds, timeout)
            timer.daemon = True
            try:
                bridge.prepare()
                reported = _session_id(bridge.session_id)
                if session_id is not None and reported != session_id:
                    raise RuntimeError("Native DeepSeek Harness resumed a different session")
                session_id = reported
                self._session_id = reported
                state_path = state_root / (session_id + ".json")
                write_json_atomic(state_path, metadata("running"))
                _append(stream, {"type": "session.started", **metadata("running"), "resumed": resumed})
                if on_session_id is not None:
                    on_session_id(session_id)
                timer.start()
                result = bridge.run(prompt, on_event=receive)
                if result.get("session_id") != session_id or result.get("model") != self.config.model:
                    raise RuntimeError("Native DeepSeek Harness result changed session or model")
                if Path(result["native_session_home"]).resolve(strict=True) != home:
                    raise RuntimeError("Native DeepSeek Harness changed its persistent home")
                if (result.get("framework") != FRAMEWORK
                        or result.get("framework_version") != FRAMEWORK_VERSION):
                    raise RuntimeError("Native DeepSeek Harness result changed framework")
                sandbox.check_workspace()
            except Exception as exc:
                error = type(exc).__name__ + ": " + str(exc)
            finally:
                timer.cancel()
                try:
                    bridge.close()
                except Exception as exc:
                    error = error or type(exc).__name__ + ": " + str(exc)
                self._bridge = None

            if session_id is None:
                raise RuntimeError("Native DeepSeek Harness failed before creating a recoverable session: " + (error or "unknown failure"))
            accounting = result.get("accounting") if result else None
            if accounting is None and callable(getattr(bridge, "accounting", None)):
                try:
                    accounting = bridge.accounting()
                except Exception as exc:
                    error = error or "Metered accounting failed: " + type(exc).__name__ + ": " + str(exc)
            cost, cumulative_cost, model_calls = None, None, None
            accounting_fields = {}
            if accounting is not None:
                try:
                    if not isinstance(accounting, dict) or accounting.get("cost_source") != "reported_phala_usage":
                        raise ValueError("Expected actual metered Phala accounting")
                    def amount(name, *, optional=False):
                        value = accounting.get(name)
                        if optional and value is None:
                            return None
                        if (isinstance(value, bool) or not isinstance(value, (int, float))
                                or not math.isfinite(value) or value < 0):
                            raise ValueError("Invalid metered " + name)
                        return float(value)
                    new_cost = amount("cost_usd")
                    new_calls = accounting.get("model_calls")
                    numbers = accounting.get("call_numbers", [])
                    if (type(new_calls) is not int or new_calls < 0 or not isinstance(numbers, list)
                            or any(type(n) is not int or n < 1 for n in numbers)
                            or len(numbers) != len(set(numbers))
                            or set(numbers).intersection(prior_numbers)):
                        raise ValueError("Metered admission identifiers are invalid or already accounted")
                    cost = None if prior_turn_cost is None else prior_turn_cost + new_cost
                    cumulative_cost = None if prior_session_cost is None else prior_session_cost + new_cost
                    reported_cumulative = amount("cumulative_session_cost_usd", optional=True)
                    if reported_cumulative is not None:
                        if cumulative_cost is not None and abs(reported_cumulative-cumulative_cost) > 1e-8:
                            raise ValueError("Metered cumulative session cost is inconsistent")
                        cumulative_cost = reported_cumulative
                    model_calls = None if prior_turn_calls is None else prior_turn_calls + new_calls
                    accounting_fields = {
                        "cost_source": "reported_phala_usage",
                        "call_numbers": [*turn_numbers, *numbers],
                        "attempt_accounting": accounting,
                    }
                    for name in ("unknown_reserve_usd", "pending_reserve_usd"):
                        current = amount(name, optional=True)
                        if current is not None:
                            previous = (saved.get("turn_" + name, 0.0) if same_turn else 0.0)
                            accounting_fields[name] = previous + current
                    accounting_state.update(
                        cumulative_session_cost_usd=cumulative_cost, turn_cost_usd=cost,
                        turn_model_calls=model_calls,
                        session_call_numbers=[*prior_numbers, *numbers],
                        turn_call_numbers=accounting_fields["call_numbers"],
                    )
                    for name in ("unknown_reserve_usd", "pending_reserve_usd"):
                        if name in accounting_fields:
                            accounting_state["turn_" + name] = accounting_fields[name]
                except (TypeError, ValueError) as exc:
                    cost, cumulative_cost, model_calls = None, None, None
                    error = error or "Metered accounting failed: " + str(exc)
            output_errors = self.contract.output_errors(workspace)
            finish = result.get("finish_reason") if result else None
            complete = finish == "completed" and not output_errors and error is None and not timed_out.is_set()
            final = result.get("final_response") if result else None
            if isinstance(final, str) and final.strip():
                _append(stream, {"role": "assistant", "content": final,
                                 "provider": "deepseek_harness", "session_id": session_id,
                                 "source": "native_final_response"})
            # Billing belongs to the shared Phala relay. Missing per-turn usage is
            # explicit rather than a fabricated zero or an SDK cost estimate.
            status = {
                **metadata("completed" if complete else "failed"), "resumed": resumed,
                "exit_code": 0 if complete else 1,
                "exit_status": "Submitted" if complete else finish or "NativeHarnessError",
                "output_errors": output_errors, "error": error,
                "timed_out": timed_out.is_set(), "native_finish_reason": finish,
                "cost_usd": cost, "cumulative_session_cost_usd": cumulative_cost,
                "model_calls": model_calls, "cost_source": "pending_metered_relay_annotation",
                **accounting_fields,
                "turn_finished_epoch": time.time(),
            }
            write_json_atomic(turn_dir / "status.json", status)
            write_json_atomic(state_path, metadata(status["status"]))
            _append(stream, {"type": "result", **status})
            return SessionTurnResult(session_id, self.config.model, status["exit_code"], stream)
