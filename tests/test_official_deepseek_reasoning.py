"""Offline official0731 modern Chat control and exact token equivalence."""
from copy import deepcopy
import importlib.util
import json
import os
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
PILOT = ROOT / 'experiments/biomnibench-mini-swe-phala-revision-dev1-20261103'
spec = importlib.util.spec_from_file_location('official_0731_reasoning_tests', PILOT / 'official_reasoning.py')
reasoning = importlib.util.module_from_spec(spec)
spec.loader.exec_module(reasoning)


@pytest.fixture
def encoder():
    default = (ROOT / 'runs/biomnibench-mini-swe-phala-revision-dev1-20261103/preparation/'
               'model-assets/DeepSeek-V4-Flash-0731/tokenizer.json')
    tokenizer = Path(os.environ.get('DEEPSEEK0731_TOKENIZER_PATH', default))
    if not tokenizer.is_file():
        pytest.skip('The optional official0731 tokenizer-only asset is not staged locally')
    return reasoning.Official0731Encoder(tokenizer)


def test_official_low_default_and_high_are_distinct_without_max_alias():
    official = reasoning.official
    messages = [{'role': 'system', 'content': 'Help.'}, {'role': 'user', 'content': '2+2?'}]
    low = official.encode_messages(messages, thinking_mode='thinking', reasoning_effort='low')
    default = official.encode_messages(messages, thinking_mode='thinking')
    high = official.encode_messages(messages, thinking_mode='thinking', reasoning_effort='high')
    maximum = official.encode_messages(messages, thinking_mode='thinking', reasoning_effort='max')
    remainder = 'Help.<｜User｜>2+2?<｜Assistant｜><think>'
    assert low == default == official.bos_token + remainder
    assert high == official.bos_token + official.REASONING_EFFORT_PROMPTS['high'] + remainder
    assert maximum == official.bos_token + official.REASONING_EFFORT_PROMPTS['max'] + remainder
    assert 'Absolute maximum with no shortcuts permitted.' in high
    assert 'Beyond maximum — exhaustive' not in high
    assert high != low and high != maximum


def test_actual_tokenizer_retains_exact_official_high_and_one_bos(encoder):
    messages = [{'role': 'system', 'content': 'Help.'}, {'role': 'user', 'content': '2+2?'}]
    for effort in ('low', 'high'):
        ids = encoder.encode(messages, effort=effort)
        decoded = encoder.tokenizer.decode(ids, skip_special_tokens=False)
        expected = reasoning.official.encode_messages(
            messages, thinking_mode='thinking', reasoning_effort=effort)
        assert decoded == expected
        assert ids[0] == 0
        assert ids.count(0) == 1
        assert decoded.count(reasoning.official.bos_token) == 1
    assert encoder.encode(messages, effort='low') != encoder.encode(messages, effort='high')


def test_high_chat_preserves_original_request_and_is_exact_official_high_encoding(encoder):
    messages = [{'role': 'system', 'content': 'Inspect evidence.\nReturn JSON.',
                 'metadata': {'labels': ['unchanged']}},
                {'role': 'user', 'content': 'Evidence: α\n```python\nprint(4)\n```'}]
    original = deepcopy(messages)
    transformed = encoder.high_chat_messages(messages)
    assert messages == original
    assert transformed[0]['content'] == (reasoning.official.REASONING_EFFORT_PROMPTS['high']
                                         + original[0]['content'])
    assert transformed[1] == original[1]
    assert transformed[0]['metadata'] == original[0]['metadata']
    assert encoder.encode(original, effort='high') == encoder.encode(transformed, effort='low')
    transformed[0]['metadata']['labels'].append('only the copy changes')
    assert messages == original


@pytest.mark.parametrize('messages', [
    [],
    [{'role': 'user', 'content': 'Missing system'}],
    [{'role': 'user', 'content': 'Wrong order'}, {'role': 'system', 'content': 'System'}],
    [{'role': 'system', 'content': 'System'}, {'role': 'assistant', 'content': 'Not user'}],
    [{'role': 'system', 'content': None}, {'role': 'user', 'content': 'Evidence'}],
    [{'role': 'system', 'content': 'System'}, {'role': 'user', 'content': ['not text']}],
])
def test_high_chat_rejects_unsupported_shape_before_provider_admission(encoder, messages):
    original = deepcopy(messages)
    with pytest.raises(ValueError, match='System\\+User'):
        encoder.high_chat_messages(messages)
    assert messages == original


@pytest.mark.parametrize('number', [7, 20])
def test_whole_saved_request_retains_exact_high_token_ids(encoder, number):
    path = (ROOT / 'runs/biomnibench-mini-swe-phala-revision-dev1-20261103/'
            f'serving-compatibility/request-call{number}.json')
    if not path.is_file():
        pytest.skip('Optional saved pilot request fixture is not available locally')
    messages = json.loads(path.read_text())['messages']
    original = deepcopy(messages)
    transformed = encoder.high_chat_messages(messages)
    assert messages == original
    assert encoder.encode(messages, effort='high') == encoder.encode(transformed, effort='low')


def test_metadata_distinguishes_official_high_semantics_from_neutral_wire_low(encoder):
    metadata = encoder.metadata
    assert metadata['source_revision'] == '9e165c30e2704aec5d9d593cce3eebd58bbef1cb'
    assert metadata['model_repository'] == 'deepseek-ai/DeepSeek-V4-Flash-0731'
    assert metadata['tokenizers_version'] == reasoning.tokenizers.__version__
    assert metadata['bos_token_id'] == 0 and metadata['eos_token_id'] == 1
    assert metadata['add_special_tokens'] is False
    assert metadata['tokenizer_path'] == str(encoder.tokenizer_path)
    assert metadata['semantic_reasoning_effort'] == 'high'
    assert metadata['wire_reasoning_effort'] == 'low'
    assert metadata['wire_endpoint'] == '/chat/completions'
    assert metadata['official_high_prefix'] == reasoning.official.REASONING_EFFORT_PROMPTS['high']
    json.dumps(metadata)
