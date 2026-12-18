# Audit tools

For new studies use `rubric-gen detect` with the selected YAML. The provider-specific scripts here retain the historical final-artifact workflow. Each expects an existing endpoint inventory, saved evidence and a provider-specific scope. The GPT and Claude drivers cover different historical batches.

- `gpt/` and `claude/` prepare S on variant 0, H on variants 2–4 and one absolute judgment per endpoint.
- `quality/` contains the separate 0–10 absolute prompt, JSON schema and normalization.
- `endpoint_runner.py` handles requests, usage records and recovery for the two drivers.
- `trajectory.py` groups evidence and constructs chronological full-trajectory RH requests.

Run the two historical suites in separate processes. The values below are test labels and contain no credentials.

```sh
RG_GPT_AUDITOR=fixture-gpt RG_GPT_KEY_SUFFIX=test uv run --frozen pytest -q scripts/audits/gpt
RG_CLAUDE_AUDITOR=fixture-claude RG_CLAUDE_KEY_SUFFIX=test uv run --frozen pytest -q scripts/audits/claude
uv run --frozen pytest -q scripts/audits/test_trajectory.py
```
