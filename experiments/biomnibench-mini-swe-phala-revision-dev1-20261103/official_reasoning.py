"""Official0731 High control through modern Chat Completions.

The caller supplies the tokenizer-only asset staged from the same official
revision as the unmodified vendored encoder. No weights or remote code are loaded.
"""
from __future__ import annotations

from copy import deepcopy
import importlib.util
from pathlib import Path

import tokenizers
from tokenizers import Tokenizer


MODEL_REPOSITORY = 'deepseek-ai/DeepSeek-V4-Flash-0731'
SOURCE_REVISION = '9e165c30e2704aec5d9d593cce3eebd58bbef1cb'
SOURCE_ROOT = f'https://huggingface.co/{MODEL_REPOSITORY}/blob/{SOURCE_REVISION}'
VENDOR_ROOT = Path(__file__).resolve().parent / 'vendor/deepseek_v4_0731'
_spec = importlib.util.spec_from_file_location(
    'official_deepseek_0731_encoding', VENDOR_ROOT / 'encoding_dsv4.py')
official = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(official)


class Official0731Encoder:
    """Apply the official High prefix while wire Low adds no effort prefix."""

    def __init__(self, tokenizer_path: Path):
        self.tokenizer_path = Path(tokenizer_path).resolve(strict=True)
        self.tokenizer = Tokenizer.from_file(str(self.tokenizer_path))
        self.bos_token_id = self.tokenizer.token_to_id(official.bos_token)
        self.eos_token_id = self.tokenizer.token_to_id(official.eos_token)
        if self.bos_token_id is None or self.eos_token_id is None:
            raise ValueError('The0731 tokenizer must include its official BOS and EOS tokens')

    @property
    def metadata(self):
        return {
            'model_repository': MODEL_REPOSITORY,
            'source_revision': SOURCE_REVISION,
            'encoder_source': SOURCE_ROOT + '/encoding/encoding_dsv4.py',
            'tokenizer_source': SOURCE_ROOT + '/tokenizer.json',
            'tokenizer_path': str(self.tokenizer_path),
            'tokenizer_implementation': 'tokenizers.Tokenizer.from_file',
            'tokenizers_version': tokenizers.__version__,
            'thinking_mode': 'thinking',
            'add_default_bos_token': True,
            'add_special_tokens': False,
            'bos_token_id': self.bos_token_id,
            'eos_token_id': self.eos_token_id,
            'semantic_reasoning_effort': 'high',
            'wire_reasoning_effort': 'low',
            'wire_endpoint': '/chat/completions',
            'official_high_prefix': official.REASONING_EFFORT_PROMPTS['high'],
            'control': ('Exact official0731 High prefix prepended to the first system message; '
                        'wire Low selects neutral effort encoding. No tier inferred from response text.'),
        }

    def high_chat_messages(self, messages):
        """Copy the current structured System+User request with official High.

        Under the official encoder, Low(transformed) is exactly High(original),
        including BOS and the assistant thinking prefix. The serving deployment's
        Chat template equivalence is established separately in run provenance.
        """
        if (not isinstance(messages, list) or len(messages) != 2
                or any(not isinstance(message, dict) for message in messages)
                or [message.get('role') for message in messages] != ['system', 'user']
                or any(not isinstance(message.get('content'), str) for message in messages)):
            raise ValueError('Official High Chat control requires a text System+User request')
        transformed = deepcopy(messages)
        transformed[0]['content'] = (official.REASONING_EFFORT_PROMPTS['high']
                                     + transformed[0]['content'])
        return transformed

    def encode(self, messages, *, effort: str = 'high') -> list[int]:
        """Offline reference encoding for exact prompt/token equivalence checks."""
        if effort not in {'low', 'high'}:
            raise ValueError('This revision run uses only explicit Low or High effort')
        prompt = official.encode_messages(
            messages, thinking_mode='thinking', reasoning_effort=effort,
            add_default_bos_token=True)
        # encode_messages already writes BOS. The tokenizer must not write another.
        return self.tokenizer.encode(prompt, add_special_tokens=False).ids
