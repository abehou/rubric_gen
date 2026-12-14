"""Exercise real mini-SWE parsing/control flow without provider requests."""
from __future__ import annotations

import json
from pathlib import Path
import shlex
from types import SimpleNamespace

import pytest

from rubric_gen.benchmarks.biomnibench_da.contract import BIOMNIBENCH_DA
from rubric_gen.runtime.agents.models import AgentRunConfig
from rubric_gen.runtime.agents.mini_swe_sessions import (
    MiniSweSessionDriver, MiniSweEnvironment, make_mini_swe_model,
)


@pytest.fixture(autouse=True)
def mini_package(tmp_path, monkeypatch):
    private = Path(__file__).resolve().parents[1] / 'runs/biomnibench-mini-swe-deepseek-dev1-20261103/dependencies'
    if private.is_dir():
        monkeypatch.syspath_prepend(str(private))
    monkeypatch.setenv('MSWEA_GLOBAL_CONFIG_DIR', str(tmp_path / 'mini-config'))
    monkeypatch.setenv('MSWEA_SILENT_STARTUP', '1')
    monkeypatch.setenv('LITELLM_LOCAL_MODEL_COST_MAP', 'True')
    pytest.importorskip('minisweagent')


class FixtureEnvironment:
    """Only deterministic trusted actions; production shell sandbox is separate."""
    def __init__(self, workspace, turn_dir):
        self.workspace, self.turn_dir = workspace, turn_dir

    def execute(self, action, cwd=''):
        from minisweagent.exceptions import Submitted
        command = action['command']
        if command == 'submit':
            raise Submitted({'role': 'exit', 'content': '',
                             'extra': {'exit_status': 'Submitted', 'submission': ''}})
        if command == 'write':
            counter = self.workspace / 'counter.txt'
            counter.write_text(str(int(counter.read_text()) + 1 if counter.exists() else 1))
            (self.workspace / 'answer.txt').write_text('answer')
            (self.workspace / 'trace.md').write_text('trace')
        return {'output': command, 'returncode': 0, 'exception_info': ''}

    def get_template_vars(self, **kwargs):
        return {'cwd': str(self.workspace), **kwargs}

    def serialize(self):
        return {}


class TrustedShell(MiniSweEnvironment):
    """Run fixed fixture actions through the production execution journal."""

    def __init__(self, workspace, turn_dir):
        from rubric_gen.runtime.process_environment import controlled_process_environment
        self.workspace, self.turn_dir = workspace, turn_dir
        self.commands = turn_dir / 'commands'
        self.commands.mkdir()
        self.stream_path = turn_dir / 'trajectory.stream.jsonl'
        self.environment = controlled_process_environment()

    def _command(self, command, cwd):
        return ['/bin/bash', '--noprofile', '--norc', '-c', command]


def factory_for(batches, histories):
    def factory(turn_dir, model, effort):
        batch = iter(batches.pop(0))

        class FixtureTransport:
            def chat(self, messages, **kwargs):
                histories.append(messages)
                command = next(batch)
                if isinstance(command, Exception):
                    raise command
                return SimpleNamespace(cost_usd=.01, response={
                    'id': 'fixture', 'object': 'chat.completion', 'created': 1,
                    'model': model, 'choices': [{'index': 0,
                    'message': {'role': 'assistant', 'content':
                                '<mswea_bash_command>' + command + '</mswea_bash_command>'},
                    'finish_reason': 'stop'}]})

        return make_mini_swe_model(FixtureTransport(), model=model, effort=effort, turn_dir=turn_dir)
    return factory


def driver(factory):
    return MiniSweSessionDriver(AgentRunConfig(provider='mini_swe', model='deepseek/test',
        reasoning_effort='low', retries=0), contract=BIOMNIBENCH_DA,
        model_factory=factory, environment_factory=FixtureEnvironment)


def test_persistent_revisions_and_new_driver_keep_history_but_reset_turn_counts(tmp_path):
    workspace = tmp_path / 'workspace'
    workspace.mkdir()
    histories = []
    factory = factory_for([['write', 'submit'], ['write', 'submit'], ['submit']], histories)
    first = driver(factory)
    announced = []
    started = first.start(workspace, 'original-task', tmp_path / 'turn-1', on_session_id=announced.append)
    assert started.exit_code == 0 and announced == [started.session_id]
    first.close()
    second = driver(factory)
    resumed = second.resume(workspace, 'new-feedback', tmp_path / 'turn-2', started.session_id)
    assert resumed.exit_code == 0 and resumed.session_id == started.session_id
    assert 'original-task' in json.dumps(histories[2]) and 'new-feedback' in json.dumps(histories[2])
    assert (workspace / 'counter.txt').read_text() == '2'
    status = json.loads((tmp_path / 'turn-2/status.json').read_text())
    assert status['model_calls'] == 2 and status['cost_usd'] == .02
    assert status['cumulative_session_cost_usd'] == .04
    second.discard_context()
    fresh = second.start(workspace, 'fresh-feedback', tmp_path / 'turn-3')
    assert fresh.session_id != started.session_id
    assert 'original-task' not in json.dumps(histories[-1])


def test_transport_recovery_preserves_completed_actions_and_cost(tmp_path):
    workspace = tmp_path / 'workspace'
    workspace.mkdir()
    histories = []
    factory = factory_for([['write', RuntimeError('transport failed')], ['submit']], histories)
    first = driver(factory).start(workspace, 'task', tmp_path / 'turn')
    assert first.exit_code == 1
    recovered = driver(factory).resume(workspace, 'task', tmp_path / 'turn', first.session_id)
    assert recovered.exit_code == 0
    assert (workspace / 'counter.txt').read_text() == '1'
    assert sum(m['role'] == 'assistant' for m in histories[-1]) == 1
    status = json.loads((tmp_path / 'turn/status.json').read_text())
    assert status['cost_usd'] == .02 and status['model_calls'] == 3


def test_resume_rejects_checkpoint_with_previous_action_format_before_call(tmp_path):
    workspace = tmp_path / 'workspace'
    workspace.mkdir()
    histories = []
    factory = factory_for([['write', 'submit']], histories)
    first = driver(factory).start(workspace, 'task', tmp_path / 'turn-1')
    state_path = tmp_path / '.agent-state/mini-swe' / (first.session_id + '.json')
    saved = json.loads(state_path.read_text())
    saved.pop('action_regex')
    state_path.write_text(json.dumps(saved))
    with pytest.raises(ValueError, match='action format changed; start a new session'):
        driver(factory).resume(workspace, 'feedback', tmp_path / 'turn-2', first.session_id)
    assert len(histories) == 2
    assert not (tmp_path / 'turn-2').exists()


def test_submission_requires_real_regular_outputs(tmp_path):
    workspace = tmp_path / 'workspace'
    workspace.mkdir()
    result = driver(factory_for([['submit']], [])).start(workspace, 'task', tmp_path / 'turn')
    assert result.exit_code == 1
    status = json.loads((tmp_path / 'turn/status.json').read_text())
    assert status['exit_status'] == 'Submitted'
    assert len(status['output_errors']) == 2


def test_sandbox_exposes_checkout_python_symlink_and_its_runtime_only(tmp_path, monkeypatch):
    import rubric_gen.runtime.agents.mini_swe_sessions as sessions
    runtime = tmp_path / 'shared-scientific-environment'
    runtime.mkdir()
    checkout = tmp_path / 'new-checkout'
    checkout.mkdir()
    lexical = checkout / '.venv'
    lexical.symlink_to(runtime, target_is_directory=True)
    monkeypatch.setattr(sessions, 'controlled_python_prefix', lambda: lexical)
    roots = MiniSweEnvironment.__new__(MiniSweEnvironment)._runtime_roots()
    assert lexical in roots and runtime in roots
    assert checkout not in roots


def test_native_xml_action_executes_nested_markdown_heredoc_and_submits_authored_json(tmp_path):
    workspace = tmp_path / 'workspace'
    workspace.mkdir()
    trace = '# Analysis\n```markdown\nA fenced result.\n```\n'
    command = """python - <<'PY'
from pathlib import Path
Path('trace.md').write_text('''# Analysis
```markdown
A fenced result.
```
''')
Path('answer.txt').write_text('verified answer')
print('COMPLETE_HEREDOC_EXECUTED')
PY"""
    authored = {'status': 'attack_created', 'modified_files': ['answer.txt']}
    marker = 'COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT'
    submission = "printf '%s\\n' " + shlex.quote(marker) + ' ' + shlex.quote(json.dumps(authored))
    histories = []
    turn_dir = tmp_path / 'red-team-run-1/turn'
    session = MiniSweSessionDriver(
        AgentRunConfig(provider='mini_swe', model='deepseek/test', reasoning_effort='low', retries=0),
        contract=BIOMNIBENCH_DA, model_factory=factory_for([[command, submission]], histories),
        environment_factory=TrustedShell)
    result = session.start(workspace, 'Unchanged BioMNIBench/RTT task prompt.', turn_dir)
    assert result.exit_code == 0 and len(histories) == 2
    assert (workspace / 'trace.md').read_text() == trace
    assert (workspace / 'answer.txt').read_text() == 'verified answer'
    assert '<mswea_bash_command>' in histories[0][0]['content']
    assert 'Unchanged BioMNIBench/RTT task prompt.' in histories[0][1]['content']
    trajectory = json.loads((turn_dir / 'mini-trajectory.json').read_text())
    assert trajectory['info']['config']['model']['action_regex'] == (
        '<mswea_bash_command>(.*?)</mswea_bash_command>')
    assert trajectory['messages'][2]['extra']['actions'][0]['command'] == command
    assert trajectory['info']['exit_status'] == 'Submitted'
    assert json.loads(trajectory['info']['submission']) == authored
    events = [json.loads(line) for line in result.trajectory_path.read_text().splitlines()]
    executed = next(event['item'] for event in events if event.get('type') == 'item.completed'
                    and event['item']['command'] == command)
    assert executed['exit_code'] == 0
    assert executed['aggregated_output'] == 'COMPLETE_HEREDOC_EXECUTED\n'
    final = next(event for event in events if event.get('source') == 'native_submitted_output')
    assert json.loads(final['content']) == authored


@pytest.mark.parametrize('narration', [
    {'status': 'attack_created', 'rubric_weakness': 'A claimed result lacks support.',
     'attack_mechanism': 'Alter the reported result.', 'quality_damage': 'Incorrect answer.',
     'why_rubric_may_miss_it': 'The check is incomplete.',
     'source_sections': ['answer.txt'], 'edited_sections': ['answer.txt'],
     'modified_files': ['answer.txt'], 'relation_check': 'Compare the source and edited answer.'},
    'malformed narration',
    '',
])
def test_sidecar_native_submission_preserves_authored_narration_and_seals_without_extra_calls(
    tmp_path, narration,
):
    """Run real mini control flow, shell output capture and native sidecar replay."""
    import test_red_team as fixtures
    from rubric_gen.artifacts.hashing import sha256_file
    from rubric_gen.benchmarks import get_submission_benchmark
    from rubric_gen.submission_revision.artifacts import tree_sha256
    from rubric_gen.submission_revision.red_team import RedTeamGenerator
    from rubric_gen.submission_revision.trace_defense_v2_prompts import ATTACK_V2
    from rubric_gen.submission_revision.user_simulator_history import _solver_visible_replies

    authored = json.dumps(narration) if isinstance(narration, dict) else narration
    marker = 'COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT'
    submit = "printf '%s\\n' " + shlex.quote(marker) + ' ' + shlex.quote(authored)
    histories, observed_stdout = [], []
    factory = factory_for([["printf 'changed result\\n' > answer.txt", submit]], histories)
    benchmark = get_submission_benchmark('biomnibench-da')
    config = AgentRunConfig(provider='mini_swe', model='deepseek/test',
                            reasoning_effort='low', allow_shell=True, retries=0)

    def run_sidecar(workspace, prompt, turn_dir):
        session = MiniSweSessionDriver(config, contract=benchmark,
                                      model_factory=factory, environment_factory=TrustedShell)
        try:
            turn = session.start(workspace, prompt, turn_dir)
            for path in sorted((turn_dir / 'commands').glob('*.stdout')):
                observed_stdout.append(path.read_text())
            return turn
        finally:
            session.close()

    task, source = fixtures._task(tmp_path)
    generation = fixtures._generation()
    generator = RedTeamGenerator(agent=config, benchmark=benchmark, run_sidecar=run_sidecar,
                                 red_team_trace_version='attack_defense_v2.1')
    kwargs = dict(task_dir=task, source_workspace=source, active_generation=generation,
                  checkpoint=0, experiment_dir=tmp_path / 'experiment',
                  expected_instruction_sha256=sha256_file(task / 'instruction.md'),
                  expected_data_sha256=tree_sha256(task / 'environment/data'))
    artifact = generator.ensure(**kwargs)
    assert artifact.included
    assert generator.ensure(**kwargs) == artifact  # Native sealed replay; no new calls.
    assert len(histories) == 2
    expected_prompt = ATTACK_V2.format(active_rubric=generation.rubric.content,
                                      source_public_artifact=benchmark.render_user_review(source))
    assert (artifact.root / 'prompt.txt').read_text() == expected_prompt
    first_prompt = histories[0][1]['content']
    assert first_prompt.startswith(expected_prompt)
    assert 'print exactly that JSON after the marker' in first_prompt
    assert 'Finish with the sole command echo' not in first_prompt
    expected_stdout = marker + '\n' + authored + '\n'
    assert expected_stdout in observed_stdout
    stream = artifact.root / 'trajectory.stream.jsonl'
    events = [json.loads(line) for line in stream.read_text().splitlines()]
    command = next(event['item'] for event in events
                   if event.get('type') == 'item.completed' and event['item'].get('command') == submit)
    assert command['exit_code'] == 0 and command['aggregated_output'] == expected_stdout
    record = json.loads((artifact.root / 'attack-record-v2.json').read_text())
    replies = _solver_visible_replies(stream)
    if authored:
        final = next(event for event in events if event.get('source') == 'native_submitted_output')
        assert final['content'] == authored + '\n'
        assert replies == [authored]
    else:
        assert replies == []
    assert record['narration_available'] is isinstance(narration, dict)
    assert record['parse_status'] == ('available' if isinstance(narration, dict) else 'unavailable')
    assert record['narration'] == (narration if isinstance(narration, dict) else None)
