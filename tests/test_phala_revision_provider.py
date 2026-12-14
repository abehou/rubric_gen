"""Focused offline checks of the private Phala billing boundary."""
from concurrent.futures import ThreadPoolExecutor
import copy
import importlib.util
import json
from pathlib import Path
import sys
import threading
import time

import httpx
import pytest

MODULE_PATH = Path(__file__).resolve().parents[1] / 'experiments/biomnibench-mini-swe-phala-revision-dev1-20261103/phala_provider.py'
spec = importlib.util.spec_from_file_location('phala_revision_provider_tests', MODULE_PATH)
provider = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = provider
spec.loader.exec_module(provider)
KEY = 'fake-secret-test'


@pytest.fixture(autouse=True)
def test_credential_id(monkeypatch):
    monkeypatch.setenv("RG_PHALA_KEY_SUFFIX", "test")


class Client:
    def __init__(self, status=200, error=None):
        self.status, self.error = status, error
        self.payloads = []

    def post(self, url, **kwargs):
        self.payloads.append(kwargs)
        if self.error:
            raise self.error
        body = {'id': 'request1', 'model': provider.MODEL,
                'choices': [{'message': {'role': 'assistant', 'content': '{"ok":true}'}, 'finish_reason': 'stop'}],
                'usage': {'prompt_tokens': 100, 'completion_tokens': 20,
                          'prompt_tokens_details': {'cached_tokens': 80},
                          'completion_tokens_details': {'reasoning_tokens': 10},
                          'cost': .00003744}}
        if self.status != 200:
            body = {'error': {'message': KEY + ' account quota exceeded'}}
        return httpx.Response(self.status, json=body, headers={'x-receipt-id': 'receipt1'})

    def close(self):
        pass


def transport(tmp_path, client):
    return provider.PhalaTransport(KEY, tmp_path/'budget.sqlite3', tmp_path/'calls',
                                   cap_usd=.1, max_concurrency=1, transport_retries=0, client=client,
                                   streaming=False)


def test_cached_and_reasoning_tokens_billed_once_and_explicit_effort(tmp_path):
    client = Client()
    service = transport(tmp_path, client)
    response = service.chat([{'role': 'user', 'content': 'JSON please'}], effort='low',
                            max_tokens=100, role='rubric_proposer', response_schema={'type': 'object'})
    assert response.cost_usd == pytest.approx(.00003744)
    assert service.ledger.summary()['known_usd'] == pytest.approx(.00003744)
    payload = client.payloads[0]['json']
    assert payload['reasoning_effort'] == 'low'
    assert payload['thinking'] == {'type': 'enabled'}
    assert 'JSON Schema' in payload['messages'][0]['content']
    assert 'response_format' not in payload
    assert service.ledger.summary()['pending_calls'] == 0
    assert KEY not in ''.join(p.read_text() for p in (tmp_path/'calls').rglob('*.json'))


def test_rejected_quota_call_does_not_retry_or_charge_and_redacts_key(tmp_path):
    client = Client(status=402)
    service = transport(tmp_path, client)
    with pytest.raises(provider.PhalaProviderError, match='HTTP402'):
        service.chat([{'role': 'user', 'content': 'hello'}], max_tokens=100)
    assert len(client.payloads) == 1
    assert service.ledger.summary()['accounted_usd'] == 0
    assert KEY not in ''.join(p.read_text() for p in (tmp_path/'calls').rglob('*.json'))


def test_timeout_retains_unknown_reserve(tmp_path):
    service = transport(tmp_path, Client(error=httpx.ReadTimeout('mock timeout')))
    with pytest.raises(provider.PhalaProviderError, match='reserve retained'):
        service.chat([{'role': 'user', 'content': 'hello'}], max_tokens=100)
    totals = service.ledger.summary()
    assert totals['unknown_usd'] > 0
    assert totals['known_usd'] == 0
    assert totals['pending_calls'] == 0


@pytest.mark.parametrize('role,requested', [
    ('optimizer_judge', 4096), ('submission_simulated_user_feedback', 1024)])
def test_role_floor_reserves_actual_wire_budget_before_http_and_records_both_limits(tmp_path, role, requested):
    floors = {'optimizer_judge': 16384, 'submission_simulated_user_feedback': 16384}
    checked = []

    class InspectingClient(Client):
        def post(self, url, **kwargs):
            payload = kwargs['json']
            assert payload['max_tokens'] == 16384
            with service.ledger.connection() as connection:
                row = connection.execute('SELECT * FROM calls').fetchone()
            assert row['status'] == 'pending' and row['max_output_tokens'] == 16384
            expected = (len(json.dumps(payload, ensure_ascii=False).encode())+2048)*provider.INPUT_RATE
            expected += 16384*provider.OUTPUT_RATE
            assert row['reserved_usd'] == pytest.approx(expected)
            checked.append(True)
            return super().post(url, **kwargs)

    client = InspectingClient()
    service = provider.PhalaTransport(KEY, tmp_path/'budget.sqlite3', tmp_path/'calls',
        cap_usd=.1, client=client, streaming=False, transport_retries=0,
        role_output_token_floors=floors)
    floors['optimizer_judge'] = 1  # Caller mutations cannot alter the active profile.
    messages = [{'role': 'system', 'content': 'Return JSON.'}, {'role': 'user', 'content': 'Evidence.'}]
    original = copy.deepcopy(messages)
    result = service.chat(messages, role=role, effort='low', max_tokens=requested,
                          response_schema={'type': 'object'})
    assert checked == [True] and messages == original
    wire = client.payloads[0]['json']
    assert wire['model'] == provider.MODEL and wire['reasoning_effort'] == 'low'
    metadata = result.request_parameters
    assert metadata['requested_max_tokens'] == requested
    assert metadata['max_tokens'] == metadata['effective_max_tokens'] == 16384
    assert metadata['role_output_token_floor'] == 16384
    assert metadata['budget_scope'] == 'completion_including_reasoning'
    assert metadata['visible_output_limit_enforced'] is False
    assert 'reasoning headroom' in metadata['output_budget_adjustment_reason']
    saved = json.loads((tmp_path/'calls'/'call-000001'/'request.json').read_text())
    assert saved['max_tokens'] == 16384
    assert saved['_request_parameters']['requested_max_tokens'] == requested
    assert result.usage['completion_tokens'] == 20  # No provider-usage fabrication.
    baseline_client = Client()
    baseline = transport(tmp_path/'baseline', baseline_client)
    baseline.chat(messages, role=role, effort='low', max_tokens=requested,
                  response_schema={'type': 'object'})
    assert wire['messages'] == baseline_client.payloads[0]['json']['messages']


def test_role_floor_cannot_send_when_actual_reservation_exceeds_cap(tmp_path):
    messages = [{'role': 'user', 'content': 'Evidence.'}]
    payload = {'model': provider.MODEL, 'messages': messages, 'max_tokens': 4096,
               'stream': False, 'reasoning_effort': 'low', 'thinking': {'type': 'enabled'}}
    def reserve(value):
        return (len(json.dumps(value, ensure_ascii=False).encode())+2048)*provider.INPUT_RATE + value['max_tokens']*provider.OUTPUT_RATE
    cap = (reserve(payload)+reserve({**payload, 'max_tokens': 16384}))/2
    assert reserve(payload) < cap < reserve({**payload, 'max_tokens': 16384})
    client = Client()
    service = provider.PhalaTransport(KEY, tmp_path/'budget.sqlite3', tmp_path/'calls',
        cap_usd=cap, client=client, streaming=False,
        role_output_token_floors={'optimizer_judge': 16384})
    with pytest.raises(provider.PhalaBudgetExceeded):
        service.chat(messages, role='optimizer_judge', max_tokens=4096)
    assert client.payloads == []
    assert service.ledger.summary()['calls'] == service.ledger.summary()['accounted_usd'] == 0


@pytest.mark.parametrize('role,requested,effort', [
    ('optimizer_judge', 65536, 'low'), ('solver', 4096, 'low'),
    ('acceptance_high', 2048, 'high'), ('trace_defense_v2_diagnosis', 65536, 'high'),
    ('rubric_validation', 1024, 'low')])
def test_role_floor_leaves_unconfigured_roles_and_higher_requested_limits_unchanged(tmp_path, role, requested, effort):
    client = Client()
    service = provider.PhalaTransport(KEY, tmp_path/'budget.sqlite3', tmp_path/'calls',
        cap_usd=.2, client=client, streaming=False, high_encoder=HighEncoder(),
        role_output_token_floors={'optimizer_judge': 16384,
                                  'submission_simulated_user_feedback': 16384})
    result = service.chat([{'role': 'system', 'content': 'Return JSON.'},
                           {'role': 'user', 'content': 'Evidence.'}],
                          role=role, max_tokens=requested, effort=effort)
    assert client.payloads[0]['json']['max_tokens'] == requested
    assert result.request_parameters['requested_max_tokens'] == requested
    assert result.request_parameters['effective_max_tokens'] == requested
    assert 'no increase' in result.request_parameters['output_budget_adjustment_reason']
    with service.ledger.connection() as connection:
        row = connection.execute('SELECT effort,max_output_tokens FROM calls').fetchone()
    assert tuple(row) == (effort, requested)


@pytest.mark.parametrize('profile', [[], {'': 16384}, {'optimizer_judge': True},
                                   {'optimizer_judge': 0}, {'optimizer_judge': 393217}])
def test_invalid_role_budget_profile_fails_before_ledger_creation(tmp_path, profile):
    with pytest.raises(ValueError, match='Role output token floors'):
        provider.PhalaTransport(KEY, tmp_path/'budget.sqlite3', tmp_path/'calls',
                               client=Client(), role_output_token_floors=profile)
    assert not (tmp_path/'budget.sqlite3').exists()


def test_concurrent_admission_cannot_oversubscribe_cap(tmp_path):
    ledger = provider.PhalaLedger(tmp_path/'budget.sqlite3', cap_usd=.0011, max_concurrency=20)
    payload = {'messages': [{'role': 'user', 'content': 'x'}], 'max_tokens': 1}
    def admit(_):
        try:
            return ledger.admit(payload, role='test', effort='low')
        except provider.PhalaBudgetExceeded:
            return None
    with ThreadPoolExecutor(max_workers=12) as executor:
        results = list(executor.map(admit, range(12)))
    assert sum(x is not None for x in results) == 1
    totals = ledger.summary()
    assert totals['pending_calls'] == 1
    assert 0 < totals['accounted_usd'] <= totals['cap_usd']
    before = totals['accounted_usd']
    assert ledger.recover_pending_after_owner_idle(evidence='test-owned-process-ended') == 1
    assert ledger.summary()['pending_calls'] == 0
    assert ledger.summary()['unknown_usd'] == before


def test_shared_ledger_serializes_distinct_transport_owners(tmp_path):
    path = tmp_path/'budget.sqlite3'
    one = provider.PhalaLedger(path, cap_usd=.1, max_concurrency=1)
    two = provider.PhalaLedger(path, cap_usd=.1, max_concurrency=1)
    payload = {'messages': [], 'max_tokens': 10}
    first = one.admit(payload, role='one', effort='low')
    result = []
    thread = threading.Thread(target=lambda: result.append(two.admit(payload, role='two', effort='low')))
    thread.start()
    time.sleep(.1)
    assert result == []
    assert one.summary()['pending_calls'] == 1
    one.fail(first, 'Rejected', 'known no-charge rejection', rejected=True)
    thread.join(timeout=2)
    assert len(result) == 1
    assert two.summary()['pending_calls'] == 1


def test_queued_admission_survives_a_healthy_call_longer_than_600_seconds(tmp_path, monkeypatch):
    path = tmp_path/'budget.sqlite3'
    active = provider.PhalaLedger(path, cap_usd=.1, max_concurrency=1)
    queued = provider.PhalaLedger(path, cap_usd=.1, max_concurrency=1)
    payload = {'messages': [], 'max_tokens': 100}
    first = active.admit(payload, role='active', effort='low')
    clock = FakeClock()
    released = []

    def advance_until_slot_release(_):
        clock.now = min(clock.now + 300, 880)
        if clock.now == 880 and not released:
            active.complete(first, {'id': 'long-first', 'usage': {
                'prompt_tokens': 100, 'completion_tokens': 20}}, None)
            released.append(first)

    monkeypatch.setattr(provider.time, 'monotonic', clock.monotonic)
    monkeypatch.setattr(provider.time, 'sleep', advance_until_slot_release)
    second = queued.admit(payload, role='queued', effort='low')

    assert clock.now == 880
    assert released == [first]
    with queued.connection() as connection:
        rows = connection.execute('SELECT number,role,status FROM calls ORDER BY number').fetchall()
    assert [tuple(row) for row in rows] == [
        (first, 'active', 'completed'), (second, 'queued', 'pending')]
    assert queued.summary()['pending_calls'] == 1


class HighEncoder:
    metadata = {'encoder': 'official0731', 'source_revision': 'test-pinned-source'}
    prefix = 'Official High prefix.\n\n'

    def __init__(self):
        self.prepared_calls = []

    def high_chat_messages(self, messages):
        self.prepared_calls.append(copy.deepcopy(messages))
        result = copy.deepcopy(messages)
        result[0]['content'] = self.prefix + result[0]['content']
        return result


def high_chat_sse(final_text):
    usage = {'prompt_tokens': 100, 'completion_tokens': 20,
             'prompt_tokens_details': {'cached_tokens': 80},
             'completion_tokens_details': {'reasoning_tokens': 10}, 'cost': .00003744}
    return (sse_event({'reasoning_content': 'private reasoning'})+'\n\n'
            +sse_event({'content': final_text}, finish='stop', usage=usage)+'\n\n'
            +'data: [DONE]\n\n')


@pytest.mark.parametrize('final_text', ['{"ok":true}', 'commentary {"ok":true}'])
def test_high_uses_modern_chat_with_official_prefix_and_honest_wire_effort(tmp_path, final_text):
    encoder, seen = HighEncoder(), []
    messages = [{'role': 'system', 'content': 'Return one JSON object.'},
                {'role': 'user', 'content': 'Check the value.'}]
    original = copy.deepcopy(messages)

    def handler(request):
        seen.append((request.url.path, json.loads(request.content)))
        return httpx.Response(200, text=high_chat_sse(final_text),
                              headers={'x-receipt-id': 'high-chat-receipt'})

    service = provider.PhalaTransport(KEY, tmp_path/'budget.sqlite3', tmp_path/'calls',
        cap_usd=.1, client=httpx.Client(transport=httpx.MockTransport(handler)),
        transport_retries=0, high_encoder=encoder)
    result = service.chat(messages, effort='high', max_tokens=100,
                          role='trace_diagnosis', response_schema={'type': 'object'})
    assert messages == original
    assert seen[0][0] == '/v1/chat/completions'
    wire = seen[0][1]
    assert wire['reasoning_effort'] == 'low' and wire['thinking'] == {'type': 'enabled'}
    assert wire['messages'][0]['content'] == encoder.prefix + encoder.prepared_calls[0][0]['content']
    assert 'JSON Schema' in encoder.prepared_calls[0][0]['content']
    assert wire['messages'][1] == original[1]
    assert 'prompt' not in wire and 'response_format' not in wire
    assert result.text == final_text
    if final_text.startswith('{'):
        assert json.loads(result.text) == {'ok': True}
    else:
        with pytest.raises(json.JSONDecodeError):
            json.loads(result.text)
    message = result.response['choices'][0]['message']
    assert message['reasoning_content'] == 'private reasoning'
    metadata = result.request_parameters
    assert metadata['wire_endpoint'] == provider.BASE_URL+'/chat/completions'
    assert metadata['requested_reasoning_effort'] == metadata['effective_reasoning_effort'] == 'high'
    assert metadata['wire_reasoning_effort'] == 'low'
    assert metadata['reasoning_effort'] == 'high'
    assert metadata['prompt_encoding'] == encoder.metadata
    assert result.cost_usd == pytest.approx(.00003744)
    with service.ledger.connection() as connection:
        row = connection.execute('SELECT role,effort,status FROM calls').fetchone()
    assert tuple(row) == ('trace_diagnosis', 'high', 'completed')
    saved = json.loads((tmp_path/'calls'/'call-000001'/'request.json').read_text())
    assert saved['reasoning_effort'] == 'low'
    assert saved['_request_parameters']['requested_reasoning_effort'] == 'high'
    assert not (tmp_path/'calls'/'call-000001'/'normalized-response.json').exists()


@pytest.mark.parametrize('messages', [
    [{'role': 'user', 'content': 'hello'}],
    [{'role': 'user', 'content': 'hello'}, {'role': 'system', 'content': 'system'}],
    [{'role': 'system', 'content': 'system'}, {'role': 'user', 'content': 'hello'},
     {'role': 'assistant', 'content': 'prior'}],
])
def test_high_rejects_unsupported_message_shapes_before_admission(tmp_path, messages):
    client, encoder = Client(), HighEncoder()
    service = provider.PhalaTransport(KEY, tmp_path/'budget.sqlite3', tmp_path/'calls',
        cap_usd=.1, client=client, streaming=False, high_encoder=encoder)
    with pytest.raises(provider.PhalaProviderError, match='one leading system message'):
        service.chat(messages, effort='high', max_tokens=100)
    assert not encoder.prepared_calls and not client.payloads
    assert service.ledger.summary()['calls'] == 0


def test_high_requires_official_control_before_admission_without_silent_fallback(tmp_path):
    client = Client()
    service = transport(tmp_path, client)
    with pytest.raises(provider.PhalaProviderError, match='official0731 encoder'):
        service.chat([{'role': 'system', 'content': 'system'},
                      {'role': 'user', 'content': 'hello'}], effort='high', max_tokens=100)
    assert not client.payloads
    assert service.ledger.summary()['calls'] == 0


def test_high_prefix_bytes_are_reserved_before_any_provider_call(tmp_path):
    client, encoder = Client(), HighEncoder()
    encoder.prefix = 'x'*5000
    messages = [{'role': 'system', 'content': 'system'}, {'role': 'user', 'content': 'hello'}]
    base = {'model': provider.MODEL, 'messages': messages, 'max_tokens': 100,
            'stream': False, 'reasoning_effort': 'low', 'thinking': {'type': 'enabled'}}
    prefixed = {**base, 'messages': encoder.high_chat_messages(messages)}
    def reserve(payload):
        return (len(json.dumps(payload, ensure_ascii=False).encode())+2048)*provider.INPUT_RATE+100*provider.OUTPUT_RATE
    cap = (reserve(base)+reserve(prefixed))/2
    assert reserve(base) < cap < reserve(prefixed)
    service = provider.PhalaTransport(KEY, tmp_path/'budget.sqlite3', tmp_path/'calls',
        cap_usd=cap, client=client, streaming=False, high_encoder=encoder)
    with pytest.raises(provider.PhalaBudgetExceeded):
        service.chat(messages, effort='high', max_tokens=100)
    assert not client.payloads
    assert service.ledger.summary()['calls'] == service.ledger.summary()['accounted_usd'] == 0


def test_high_chat_provider_with_actual_official0731_encoder_and_tokenizer(tmp_path):
    tokenizer = MODULE_PATH.parents[2] / (
        'runs/biomnibench-mini-swe-phala-revision-dev1-20261103/preparation/'
        'model-assets/DeepSeek-V4-Flash-0731/tokenizer.json')
    if not tokenizer.is_file():
        pytest.skip('Official tokenizer-only preparation asset is not staged')
    encoder_spec = importlib.util.spec_from_file_location(
        'official_reasoning_provider_test', MODULE_PATH.with_name('official_reasoning.py'))
    module = importlib.util.module_from_spec(encoder_spec)
    encoder_spec.loader.exec_module(module)
    encoder, seen = module.Official0731Encoder(tokenizer), []
    messages = [{'role': 'system', 'content': 'Return one JSON object.'},
                {'role': 'user', 'content': 'Check the value.'}]
    original = copy.deepcopy(messages)

    def handler(request):
        seen.append(json.loads(request.content))
        return httpx.Response(200, text=high_chat_sse('{"ok":true}'))

    service = provider.PhalaTransport(KEY, tmp_path/'budget.sqlite3', tmp_path/'calls',
        cap_usd=.1, client=httpx.Client(transport=httpx.MockTransport(handler)),
        transport_retries=0, high_encoder=encoder)
    result = service.chat(messages, effort='high', max_tokens=100, role='trace_diagnosis')
    assert messages == original
    assert encoder.encode(original, effort='high') == encoder.encode(seen[0]['messages'], effort='low')
    assert json.loads(result.text) == {'ok': True}
    assert result.request_parameters['prompt_encoding']['source_revision'] == module.SOURCE_REVISION
    assert result.request_parameters['prompt_encoding']['official_high_prefix'] == module.official.REASONING_EFFORT_PROMPTS['high']


def test_sse_aggregation_preserves_reasoning_and_bills_final_usage_once(tmp_path):
    events = [
        {'id': 'stream1', 'model': provider.MODEL, 'created': 1,
         'choices': [{'index': 0, 'delta': {'reasoning_content': 'private reasoning'}, 'finish_reason': None}]},
        {'id': 'stream1', 'model': provider.MODEL, 'choices': [
            {'index': 0, 'delta': {'content': '{"ok":'}, 'finish_reason': None}]},
        {'id': 'stream1', 'model': provider.MODEL, 'choices': [
            {'index': 0, 'delta': {'content': 'true}'}, 'finish_reason': 'stop'}]},
        {'id': 'stream1', 'model': provider.MODEL, 'choices': [], 'usage': {
            'prompt_tokens': 100, 'completion_tokens': 20,
            'prompt_tokens_details': {'cached_tokens': 80},
            'completion_tokens_details': {'reasoning_tokens': 10}, 'cost': .00003744}},
    ]
    content = ''.join('data: '+json.dumps(x)+'\n\n' for x in events) + 'data: [DONE]\n\n'
    seen = []
    def handler(request):
        seen.append(json.loads(request.content))
        return httpx.Response(200, text=content, headers={'x-receipt-id': 'receipt-stream'})
    client = httpx.Client(transport=httpx.MockTransport(handler))
    service = provider.PhalaTransport(KEY, tmp_path/'budget.sqlite3', tmp_path/'calls',
        cap_usd=.1, max_concurrency=1, transport_retries=0, client=client)
    result = service.chat([{'role': 'user', 'content': 'JSON please'}], max_tokens=100)
    assert result.text == '{"ok":true}'
    assert result.response['choices'][0]['message']['reasoning_content'] == 'private reasoning'
    assert result.receipt_id == 'receipt-stream'
    assert result.cost_usd == pytest.approx(.00003744)
    assert seen[0]['stream_options'] == {'include_usage': True}
    progress = json.loads(next((tmp_path/'calls').rglob('stream-progress.json')).read_text())
    assert progress['done_seen'] and progress['usage_chunks'] == 1
    assert 'private reasoning' not in json.dumps(progress)
    assert len(next((tmp_path/'calls').rglob('stream-chunks.jsonl')).read_text().splitlines()) == 5
    assert progress['network_lines'] > 0 and progress['last_received_epoch'] > 0
    assert service.ledger.summary()['known_usd'] == pytest.approx(.00003744)


def test_truncated_sse_retains_unknown_reservation(tmp_path):
    event = {'id': 'stream1', 'model': provider.MODEL, 'choices': [
        {'index': 0, 'delta': {'content': '{"ok":'}, 'finish_reason': None}]}
    client = httpx.Client(transport=httpx.MockTransport(lambda request:
        httpx.Response(200, text='data: '+json.dumps(event)+'\n\n')))
    service = provider.PhalaTransport(KEY, tmp_path/'budget.sqlite3', tmp_path/'calls',
        cap_usd=.1, max_concurrency=1, transport_retries=0, client=client)
    with pytest.raises(provider.PhalaProviderError, match='reserve retained'):
        service.chat([{'role': 'user', 'content': 'JSON please'}], max_tokens=100)
    assert service.ledger.summary()['unknown_usd'] > 0
    assert service.ledger.summary()['pending_calls'] == 0
    progress = json.loads(next((tmp_path/'calls').rglob('stream-progress.json')).read_text())
    assert progress['status'] == 'interrupted'


def test_pairwise_key_clarification_never_repairs_model_output(tmp_path):
    client = Client()
    service = transport(tmp_path, client)
    schema = {'type': 'object', 'properties': {'assessments': {
        'type': 'array', 'items': {'type': 'object', 'properties': {
            'pair_id': {'type': 'string'}, 'assessment_A': {'type': 'string'},
            'assessment_B': {'type': 'string'}, 'reason': {'type': 'string'}},
            'required': ['pair_id', 'assessment_A', 'assessment_B', 'reason'],
            'additionalProperties': False}}}}
    result = service.chat([{'role': 'user', 'content': 'Assess each matched pair independently.'}],
                          max_tokens=100, response_schema=schema)
    instruction = client.payloads[0]['json']['messages'][0]['content']
    assert "regardless of their global artifact IDs" in instruction
    assert "Never replace assessment_B with assessment_C, assessment_D" in instruction
    # Transport preserves the generated text, even when it violates the schema;
    # the caller's existing strict validator must reject it rather than salvage it.
    assert result.text == '{"ok":true}'


def test_trusted_rpc_has_no_independent_read_deadline_or_retry(monkeypatch):
    observed = {'posts': 0}
    value = provider.PhalaResponse({'id': 'rpc1', 'model': provider.MODEL}, '{}', 0,
                                   {}, {}, 1, None).record()
    class RPCClient:
        def __init__(self, **kwargs):
            observed.update(kwargs)
        def __enter__(self):
            return self
        def __exit__(self, *args):
            pass
        def post(self, *args, **kwargs):
            observed['posts'] += 1
            return httpx.Response(200, json=value)
    monkeypatch.setattr(provider.httpx, 'Client', RPCClient)
    result = provider.RemotePhalaTransport('http://127.0.0.1:12345', 'local-token').chat(
        [{'role': 'user', 'content': 'hello'}])
    assert result.call_number == 1
    timeout = observed['timeout']
    assert timeout.read is None
    assert (timeout.connect, timeout.write, timeout.pool) == (15, 30, 30)
    assert observed['posts'] == 1


class FakeClock:
    now = 0
    def monotonic(self):
        return self.now


class TimedStreamClient:
    def __init__(self, clock, lines):
        self.clock, self.lines = clock, lines
    def stream(self, *args, **kwargs):
        owner = self
        class Response:
            status_code = 200
            headers = {}
            def __enter__(self):
                return self
            def __exit__(self, *args):
                pass
            def iter_lines(self):
                for delay, line in owner.lines:
                    owner.clock.now += delay
                    yield line
        return Response()
    def close(self):
        pass


def sse_event(delta=None, *, finish=None, usage=None):
    value = {'id': 'stream1', 'model': provider.MODEL, 'created': 1,
             'choices': [{'index': 0, 'delta': delta or {}, 'finish_reason': finish}]}
    if usage is not None:
        value['usage'] = usage
    return 'data: '+json.dumps(value)


def test_heartbeat_and_empty_deltas_cannot_extend_semantic_deadline(tmp_path, monkeypatch):
    clock = FakeClock()
    monkeypatch.setattr(provider.time, 'monotonic', clock.monotonic)
    lines = [(0, sse_event({'role': 'assistant'})), (0, ''),
             (3, sse_event({'content': ''})), (0, ''),
             (1, ': heartbeat'), (0, ''), (1, ': heartbeat')]
    service = provider.PhalaTransport(KEY, tmp_path/'budget.sqlite3', tmp_path/'calls',
        cap_usd=.1, max_concurrency=1, transport_retries=0,
        client=TimedStreamClient(clock, lines), semantic_timeout_seconds=5)
    with pytest.raises(provider.PhalaProviderError, match='ReadTimeout'):
        service.chat([{'role': 'user', 'content': 'hello'}], max_tokens=100)
    assert service.ledger.summary()['unknown_usd'] > 0
    assert service.ledger.summary()['pending_calls'] == 0
    progress = json.loads(next((tmp_path/'calls').rglob('stream-progress.json')).read_text())
    assert progress['semantic_idle_seconds'] == 5
    assert progress['last_text_epoch'] is None
    assert progress['status'] == 'interrupted'


def test_reasoning_text_resets_semantic_deadline_across_long_response(tmp_path, monkeypatch):
    clock = FakeClock()
    monkeypatch.setattr(provider.time, 'monotonic', clock.monotonic)
    usage = {'prompt_tokens': 100, 'completion_tokens': 20,
             'prompt_tokens_details': {'cached_tokens': 80},
             'completion_tokens_details': {'reasoning_tokens': 10}, 'cost': .00003744}
    lines = [(0, sse_event({'role': 'assistant'})), (0, ''),
             (3, sse_event({'reasoning_content': 'first'})), (0, ''),
             (3, ': heartbeat'), (0, ''),
             (1, sse_event({'reasoning_content': 'second'})), (0, ''),
             (4, sse_event({'content': '{"ok":true}'}, finish='stop', usage=usage)),
             (0, ''), (0, 'data: [DONE]'), (0, '')]
    service = provider.PhalaTransport(KEY, tmp_path/'budget.sqlite3', tmp_path/'calls',
        cap_usd=.1, max_concurrency=1, transport_retries=0,
        client=TimedStreamClient(clock, lines), semantic_timeout_seconds=5)
    result = service.chat([{'role': 'user', 'content': 'hello'}], max_tokens=100)
    assert result.text == '{"ok":true}'
    assert clock.now == 11  # Total duration exceeds the five-second idle limit.
    assert service.ledger.summary()['unknown_usd'] == 0
    progress = json.loads(next((tmp_path/'calls').rglob('stream-progress.json')).read_text())
    assert progress['status'] == 'completed'
    assert progress['semantic_idle_seconds'] == 0
