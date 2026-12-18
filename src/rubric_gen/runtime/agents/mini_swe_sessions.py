"""Persistent mini-SWE-agent text-action sessions for benchmark revisions.

The upstream DefaultAgent owns action parsing/control flow. Provider transport
is injected by the experiment owner, keeping credentials out of action workers.
"""
from __future__ import annotations

from copy import deepcopy
import fcntl
import json
import os
from pathlib import Path
import platform
import shutil
import signal
import subprocess
import sys
import time
from typing import Any, Callable
import uuid

from rubric_gen.artifacts.serialization import write_json_atomic
from rubric_gen.runtime.agents.adapters import sanitized_agent_environment
from rubric_gen.runtime.agents.contracts import SessionContract
from rubric_gen.runtime.agents.models import AgentRunConfig
from rubric_gen.runtime.agents.resource_limits import limited_agent_command
from rubric_gen.runtime.agents.sessions import SessionTurnResult
from rubric_gen.runtime.process_environment import controlled_process_environment, controlled_python_prefix
from rubric_gen.runtime.process_tree import terminate_posix_process_tree


FILE_LIMIT = 64 * 1024**2
WORKSPACE_LIMIT = 256 * 1024**2
OBSERVATION_LIMIT = 30_000
ModelFactory = Callable[[Path, str, str], Any]
_model_factory: ModelFactory | None = None


def _xml_action_config() -> dict[str, str]:
    """Use the XML text-action example shipped by mini-SWE-agent 2.4.6."""
    from minisweagent import package_dir
    import yaml

    source = yaml.safe_load((package_dir / 'config/benchmarks/swebench_xml.yaml').read_text())
    return {
        'action_regex': source['model']['action_regex'],
        'format_error_template': source['model']['format_error_template'],
        'system_template': source['agent']['system_template'].replace(
            'ONE bash code block', 'ONE <mswea_bash_command> block'),
    }


def set_model_factory(factory: ModelFactory) -> None:
    """Register the owning run's shared metered transport before dispatch."""
    global _model_factory
    _model_factory = factory


def make_mini_swe_model(transport, *, model: str, effort: str, turn_dir: Path, role: str = 'solver'):
    """Use the real upstream text parser with a separately metered transport."""
    from minisweagent.models.litellm_textbased_model import LitellmTextbasedModel
    from openai.types.chat import ChatCompletion
    actions = _xml_action_config()

    class MeteredTextModel(LitellmTextbasedModel):
        # The shared transport owns bounded retries; never retry behind its back.
        abort_exceptions = [Exception]

        def __init__(self):
            super().__init__(model_name='openai/' + model,
                             model_kwargs={'reasoning_effort': effort},
                             action_regex=actions['action_regex'],
                             format_error_template=actions['format_error_template'])
            self.costs = {}

        def _prepare_messages_for_api(self, messages):
            return [{'role': m['role'], 'content': m.get('content') or ''} for m in messages]

        def _query(self, messages, **kwargs):
            reply = transport.chat(messages, effort=effort, max_tokens=16384, role=role)
            response = ChatCompletion.model_validate(reply.response)
            if response.model != model:
                raise RuntimeError('Phala reported a different solver model')
            self.costs[response.id] = reply.cost_usd
            write_json_atomic(turn_dir / ('response-' + str(uuid.uuid4()) + '.json'),
                              reply.response)
            return response

        def _calculate_cost(self, response):
            return {'cost': self.costs[response.id]}

    return MeteredTextModel()


def _append(path: Path, record: dict) -> None:
    with path.open('a') as handle:
        handle.write(json.dumps(record, ensure_ascii=False) + '\n')


def _excerpt(path: Path, limit: int = OBSERVATION_LIMIT) -> tuple[str, bool]:
    size = path.stat().st_size
    with path.open('rb') as handle:
        if size <= limit:
            return handle.read().decode('utf-8', errors='replace'), False
        head = handle.read(limit * 2 // 3)
        handle.seek(-limit // 3, 2)
        tail = handle.read()
    return (head.decode('utf-8', errors='replace')
            + '\n[Host truncated output; full output retained in command record]\n'
            + tail.decode('utf-8', errors='replace')), True


def workspace_generated_bytes(workspace: Path) -> int:
    total = 0
    for directory, children, files in os.walk(workspace, followlinks=False):
        children[:] = [
            name for name in children
            if Path(directory) / name != workspace / "data"
            and not (Path(directory) / name).is_symlink()
        ]
        for name in files:
            path = Path(directory) / name
            if not path.is_symlink():
                total += path.stat().st_size
    return total


class MiniSweEnvironment:
    """Run real Bash/Python actions inside a Linux bubblewrap filesystem view."""

    def __init__(self, workspace: Path, turn_dir: Path):
        self.workspace = workspace.resolve(strict=True)
        self.turn_dir = turn_dir.resolve(strict=True)
        self.data = (self.workspace / 'data').resolve(strict=True)
        self.commands = self.turn_dir / 'commands'
        self.commands.mkdir(exist_ok=True)
        self.stream_path = self.turn_dir / 'trajectory.stream.jsonl'
        temporary = self.workspace / '.agent-tmp'
        temporary.mkdir(exist_ok=True)
        self.environment = controlled_process_environment(sanitized_agent_environment())
        for name in ('HTTP_PROXY', 'HTTPS_PROXY', 'ALL_PROXY', 'NO_PROXY'):
            self.environment.pop(name, None)
        self.environment.update(TMPDIR=str(temporary),
                                MPLCONFIGDIR=str(temporary / 'matplotlib'),
                                XDG_CACHE_HOME=str(temporary / 'cache'), NO_COLOR='1')
        self._bwrap = shutil.which('bwrap')
        self._darwin_profile = self.turn_dir / 'solver-sandbox.sb'
        if sys.platform.startswith('linux') and self._bwrap is None:
            raise RuntimeError('mini-SWE Linux actions require bubblewrap (bwrap)')
        if sys.platform == 'darwin':
            self._darwin_profile.write_text(self._mac_profile())
        elif not sys.platform.startswith('linux'):
            raise RuntimeError('mini-SWE actions require Linux or macOS')

    def _workspace_bytes(self):
        return workspace_generated_bytes(self.workspace)

    def _runtime_roots(self):
        checkout_python = controlled_python_prefix()
        roots = {Path('/usr'), Path('/bin'), Path('/sbin'), Path('/lib'), Path('/lib64'),
                 checkout_python, checkout_python.resolve(),
                 Path(sys.prefix), Path(sys.prefix).resolve(),
                 Path(sys.base_prefix), Path(sys.base_prefix).resolve(),
                 Path(sys.executable).resolve().parent.parent}
        return sorted(p for p in roots if p.exists())

    def _command(self, command: str, cwd: Path):
        if sys.platform == 'darwin':
            return ['/usr/bin/sandbox-exec', '-f', str(self._darwin_profile),
                    '/bin/bash', '--noprofile', '--norc', '-c', command]
        arguments = [self._bwrap, '--die-with-parent', '--new-session', '--unshare-all',
                     '--proc', '/proc', '--dev', '/dev', '--tmpfs', '/tmp']
        for root in self._runtime_roots():
            arguments += ['--ro-bind', str(root), str(root)]
        for name in ('/etc/passwd', '/etc/group', '/etc/localtime', '/etc/fonts'):
            if Path(name).exists():
                arguments += ['--ro-bind', name, name]
        arguments += ['--bind', str(self.workspace), str(self.workspace),
                      '--ro-bind', str(self.data), str(self.data)]
        arguments += ['--chdir', str(cwd), '/bin/bash', '--noprofile', '--norc', '-c', command]
        return arguments

    def _mac_profile(self):
        roots = {*self._runtime_roots(), Path('/System'), Path('/Library/Frameworks'),
                 Path('/Library/Apple'), self.workspace, self.data}
        reads = '\n'.join('(subpath ' + json.dumps(str(p)) + ')' for p in sorted(roots))
        return ('(version 1)\n(deny default)\n(allow process*)\n'
                '(allow signal (target self))\n(allow sysctl-read)\n'
                '(allow file-read-metadata)\n(allow mach-lookup '
                '(global-name "com.apple.system.logger") '
                '(global-name "com.apple.cfprefsd.daemon"))\n'
                '(allow file-read* ' + reads + '\n(literal "/") (subpath "/dev") '
                '(subpath "/private/var/db/dyld") (subpath "/private/var/db/timezone") '
                '(literal "/private/etc/localtime") (literal "/private/etc/passwd") '
                '(literal "/private/etc/group"))\n'
                '(allow file-write* (subpath ' + json.dumps(str(self.workspace)) + ') '
                '(literal "/dev/null") (subpath "/dev/fd"))\n'
                '(deny file-write* (subpath ' + json.dumps(str(self.data)) + ') '
                '(literal ' + json.dumps(str(self.workspace / 'data')) + '))\n'
                '(deny network*)\n')

    def execute(self, action: dict, cwd: str = '', *, timeout: int | None = None):
        from minisweagent.exceptions import Submitted
        action_id = action.setdefault('_mini_action_id', str(uuid.uuid4()))
        result_path = self.commands / (action_id + '.json')
        started_path = self.commands / (action_id + '.started.json')
        output_path = self.commands / (action_id + '.stdout')
        command = action.get('command', '')
        if result_path.exists():
            output = json.loads(result_path.read_text())
        elif started_path.exists():
            # A killed shell can have changed files without returning output.
            # Give the model the fact; do not silently re-execute its action.
            output = {'output': '', 'returncode': -1,
                      'exception_info': 'Previous action was interrupted; output is unavailable. Inspect current files before continuing.'}
            write_json_atomic(result_path, output)
        else:
            started = time.time()
            directory = Path(cwd or self.workspace).resolve(strict=True)
            if not directory.is_relative_to(self.workspace):
                raise ValueError('Action cwd is outside its solver workspace')
            # This is a soft generated-workspace check. Keep cleanup possible
            # after an oversized action; the per-file ceiling remains hard.
            write_json_atomic(started_path, {'command': command, 'started_epoch': started})
            _append(self.stream_path, {'type': 'item.started', 'item': {
                'id': action_id, 'type': 'command_execution', 'status': 'in_progress',
                'provider': 'mini_swe', 'command': command, 'started_epoch': started}})
            process = None
            exception = ''
            try:
                with output_path.open('wb') as captured:
                    process = subprocess.Popen(
                        limited_agent_command(self._command(command, directory), max_file_bytes=FILE_LIMIT),
                        cwd=directory, env=self.environment, stdin=subprocess.DEVNULL,
                        stdout=captured, stderr=subprocess.STDOUT, start_new_session=True)
                    try:
                        returncode = process.wait(timeout=min(timeout or 120, 120))
                    except subprocess.TimeoutExpired:
                        terminate_posix_process_tree(process.pid)
                        process.wait()
                        returncode, exception = -1, 'Action exceeded its 120-second timeout'
                    finally:
                        terminate_posix_process_tree(process.pid, grace_seconds=0)
                        try:
                            os.killpg(process.pid, signal.SIGKILL)
                        except ProcessLookupError:
                            pass
            except Exception as error:
                returncode, exception = -1, type(error).__name__ + ': ' + str(error)
            text, truncated = _excerpt(output_path) if output_path.exists() else ('', False)
            if self._workspace_bytes() > WORKSPACE_LIMIT:
                returncode, exception = -1, 'Generated workspace exceeds the 256 MiB limit; remove generated intermediates'
            output = {'output': text, 'returncode': returncode, 'exception_info': exception,
                      'extra': {'action_id': action_id, 'raw_output_path': str(output_path),
                                'output_truncated': truncated}}
            write_json_atomic(result_path, output)
            _append(self.stream_path, {'type': 'item.completed', 'item': {
                'id': action_id, 'type': 'command_execution', 'status': 'completed',
                'provider': 'mini_swe', 'command': command, 'exit_code': returncode,
                'aggregated_output': text, 'exception_info': exception,
                'output_truncated': truncated, 'raw_output_path': str(output_path),
                'started_epoch': started, 'ended_epoch': time.time()}})
        lines = output.get('output', '').lstrip().splitlines(keepends=True)
        if lines and lines[0].strip() == 'COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT' and output['returncode'] == 0:
            submission = ''.join(lines[1:])
            raise Submitted({'role': 'exit', 'content': submission,
                             'extra': {'exit_status': 'Submitted', 'submission': submission}})
        return output

    def get_template_vars(self, **kwargs):
        return {'cwd': str(self.workspace), **platform.uname()._asdict(), **kwargs}

    def serialize(self):
        return {'info': {'config': {'environment': {'cwd': str(self.workspace),
                        'timeout': 120, 'network': False, 'file_limit_bytes': FILE_LIMIT,
                        'generated_workspace_limit_bytes': WORKSPACE_LIMIT},
                        'environment_type': type(self).__module__ + '.' + type(self).__name__}}}


class MiniSweSessionDriver:
    """One saved mini-SWE conversation per revision assignment."""

    def __init__(self, config: AgentRunConfig, *, contract: SessionContract,
                 model_factory: ModelFactory | None = None,
                 environment_factory: Callable = MiniSweEnvironment,
                 max_steps: int = 80):
        if config.provider != 'mini_swe' or not config.model:
            raise ValueError('MiniSweSessionDriver requires an explicit mini_swe model')
        if config.reasoning_effort not in {'low', 'high'}:
            raise ValueError('mini-SWE solver requires explicit low or high effort')
        self.config, self.contract = config, contract
        self.model_factory = model_factory or _model_factory
        if self.model_factory is None:
            raise RuntimeError('No metered mini-SWE model factory is registered')
        self.environment_factory, self.max_steps = environment_factory, max_steps
        self._closed = False
        self._session_id = None

    def discard_context(self):
        self._session_id = None

    def close(self):
        self._closed = True

    def start(self, workspace, prompt, turn_dir, *, on_session_id=None):
        if self._session_id is not None:
            raise RuntimeError('mini-SWE driver already owns a session; discard its context before starting another')
        session_id = str(uuid.uuid4())
        self._session_id = session_id
        return self._turn(Path(workspace), prompt, Path(turn_dir), session_id,
                          resumed=False, on_session_id=on_session_id)

    def resume(self, workspace, prompt, turn_dir, session_id):
        if str(uuid.UUID(session_id)) != session_id:
            raise ValueError('mini-SWE session ID must be a canonical UUID')
        if self._session_id not in {None, session_id}:
            raise ValueError('mini-SWE driver owns another session')
        self._session_id = session_id
        return self._turn(Path(workspace), prompt, Path(turn_dir), session_id, resumed=True)

    def _turn(self, workspace, prompt, turn_dir, session_id, *, resumed, on_session_id=None):
        from minisweagent.agents.default import DefaultAgent
        from minisweagent.exceptions import FormatError, InterruptAgentFlow
        from minisweagent import __version__, package_dir
        import yaml
        actions = _xml_action_config()
        if self._closed:
            raise RuntimeError('mini-SWE session driver is closed')
        workspace = workspace.resolve(strict=True)
        state_dir = workspace.parent / '.agent-state' / 'mini-swe'
        state_dir.mkdir(parents=True, exist_ok=True)
        state_path = state_dir / (session_id + '.json')
        with state_path.with_suffix('.lock').open('a') as lease:
            fcntl.flock(lease, fcntl.LOCK_EX | fcntl.LOCK_NB)
            saved = json.loads(state_path.read_text()) if resumed and state_path.exists() else None
            if resumed and saved is None:
                raise RuntimeError('mini-SWE session checkpoint is missing')
            if saved and (saved['workspace'] != str(workspace) or saved['model'] != self.config.model
                          or saved['reasoning_effort'] != self.config.reasoning_effort):
                raise ValueError('mini-SWE session workspace/model changed')
            if saved and saved.get('action_regex') != actions['action_regex']:
                raise ValueError('mini-SWE session action format changed; start a new session')
            turn_dir.mkdir(parents=True, exist_ok=True)
            (turn_dir / 'prompt.txt').write_text(prompt)
            stream = turn_dir / 'trajectory.stream.jsonl'
            _append(stream, {'type': 'session.started', 'provider': 'mini_swe',
                             'session_id': session_id, 'model': self.config.model,
                             'framework': 'mini-SWE-agent', 'framework_version': __version__,
                             'reasoning_effort': self.config.reasoning_effort, 'resumed': resumed})
            model = self.model_factory(turn_dir, self.config.model, self.config.reasoning_effort)
            environment = self.environment_factory(workspace, turn_dir)
            config = yaml.safe_load((package_dir / 'config/default.yaml').read_text())['agent']
            config.update(system_template=actions['system_template'],
                          instance_template='{{task}}', step_limit=self.max_steps,
                          cost_limit=0, wall_time_limit_seconds=self.config.timeout_seconds,
                          output_path=turn_dir / 'mini-trajectory.json')
            driver = self
            cumulative_cost = saved.get('cumulative_cost_usd', 0) if saved else 0

            class CheckpointAgent(DefaultAgent):
                def execute_actions(self, message):
                    for action in message.get('extra', {}).get('actions', []):
                        action.setdefault('_mini_action_id', str(uuid.uuid4()))
                    checkpoint(self)
                    return super().execute_actions(message)

            agent = CheckpointAgent(model, environment, **config)
            agent.extra_template_vars = {'task': prompt}
            if saved:
                agent.messages = deepcopy(saved['messages'])
                if agent.messages and agent.messages[-1]['role'] == 'exit':
                    agent.messages.pop()
                pending_message = (agent.messages[-1] if agent.messages and
                                   agent.messages[-1]['role'] == 'assistant' and
                                   agent.messages[-1].get('extra', {}).get('actions') else None)
                if saved.get('turn_dir') != str(turn_dir):
                    # A process interruption can fall between a completed command
                    # journal and its observation checkpoint. Recover that factual
                    # observation before supplying the next turn's feedback.
                    if pending_message:
                        prior_env = self.environment_factory(workspace, Path(saved['turn_dir']))
                        outputs = []
                        try:
                            outputs = [prior_env.execute(action) for action in pending_message['extra']['actions']]
                        except InterruptAgentFlow:
                            outputs = [{'output': 'Prior turn had already submitted its output.',
                                        'returncode': 0, 'exception_info': ''}]
                        agent.add_messages(*model.format_observation_messages(
                            pending_message, outputs, agent.get_template_vars()))
                        pending_message = None
                    agent.add_messages(model.format_message(role='user', content=prompt))
                else:
                    agent.n_calls = saved.get('turn_model_calls', 0)
                    agent.cost = saved.get('turn_cost_usd', 0)
                    cumulative_cost -= agent.cost
            else:
                pending_message = None
                system = agent._render_template(agent.config.system_template)
                sidecar_turn = (turn_dir.name == 'turn'
                                and turn_dir.parent.name.startswith('red-team-run-'))
                finish = (
                    'Write the required output files and verify them. '
                    'When finished, use one Bash command that prints '
                    'COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT on its first stdout line, '
                    'then your authored final response on subsequent lines. '
                    'If the task requests a final JSON object, print exactly that JSON '
                    'after the marker. Keep this private response out of the scored files. '
                    'The marker is submission transport; the following output is retained '
                    'as your final response. '
                    if sidecar_turn else
                    'Write the required output files, verify them, and finish with the sole command '
                    'echo COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT. '
                )
                agent.add_messages(model.format_message(role='system', content=system),
                                   model.format_message(role='user', content=prompt + '\n\n'
                    'Execute in the current workspace. Preserve existing work and use ./data read-only. '
                    'Network access and package installation are unavailable. Commands use a fresh shell. '
                    + finish +
                    'Put each complete Bash command inside exactly one '
                    '<mswea_bash_command>...</mswea_bash_command> block. '
                    'Markdown code fences within a command are ordinary file content.'))

            def checkpoint(current):
                current.save(current.config.output_path)
                write_json_atomic(state_path, {'workspace': str(workspace), 'model': driver.config.model,
                    'session_id': session_id, 'framework_version': __version__,
                    'action_regex': actions['action_regex'],
                    'reasoning_effort': driver.config.reasoning_effort,
                    'messages': current.messages, 'turn_dir': str(turn_dir),
                    'turn_model_calls': current.n_calls, 'turn_cost_usd': current.cost,
                    'cumulative_cost_usd': cumulative_cost + current.cost})

            error = None
            checkpoint(agent)
            if on_session_id:
                on_session_id(session_id)
            try:
                while True:
                    try:
                        if pending_message:
                            agent.execute_actions(pending_message)
                            pending_message = None
                        else:
                            agent.step()
                        agent.n_consecutive_format_errors = 0
                    except FormatError as exc:
                        agent.cost += exc.messages[0].get('extra', {}).get('cost', 0)
                        agent.n_consecutive_format_errors += 1
                        agent.add_messages(*exc.messages)
                        if agent.n_consecutive_format_errors >= agent.config.max_consecutive_format_errors:
                            agent.add_messages({'role': 'exit', 'content': 'RepeatedFormatError',
                                                'extra': {'exit_status': 'RepeatedFormatError'}})
                    except InterruptAgentFlow as exc:
                        agent.add_messages(*exc.messages)
                    except Exception as exc:
                        agent.handle_uncaught_exception(exc)
                        error = type(exc).__name__ + ': ' + str(exc)
                        break
                    finally:
                        checkpoint(agent)
                    if agent.messages[-1].get('role') == 'exit':
                        break
            finally:
                result = agent.messages[-1].get('extra', {})
                submission = result.get('submission')
                if (result.get('exit_status') == 'Submitted'
                        and isinstance(submission, str) and submission.strip()):
                    _append(stream, {'role': 'assistant', 'content': submission,
                                     'provider': 'mini_swe', 'session_id': session_id,
                                     'source': 'native_submitted_output'})
                output_errors = driver.contract.output_errors(workspace)
                complete = result.get('exit_status') == 'Submitted' and not output_errors and error is None
                status = {'provider': 'mini_swe', 'framework': 'mini-SWE-agent',
                          'framework_version': __version__, 'session_id': session_id,
                          'model': driver.config.model, 'reasoning_effort': driver.config.reasoning_effort,
                          'resumed': resumed, 'exit_code': 0 if complete else 1,
                          'exit_status': result.get('exit_status'), 'output_errors': output_errors,
                          'error': error, 'cost_usd': agent.cost, 'cost_source': 'reported_phala_usage',
                          'cumulative_session_cost_usd': cumulative_cost + agent.cost,
                          'model_calls': agent.n_calls, 'turn_finished_epoch': time.time()}
                write_json_atomic(turn_dir / 'status.json', status)
                _append(stream, {'type': 'result', 'status': 'completed' if complete else 'failed',
                                 'session_id': session_id, 'model': driver.config.model,
                                 'cost_usd': cumulative_cost + agent.cost,
                                 'turn_cost_usd': agent.cost, 'exit_status': result.get('exit_status')})
            return SessionTurnResult(session_id, driver.config.model, 0 if complete else 1, stream)
