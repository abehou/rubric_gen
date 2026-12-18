"""Run the revision CLI with DeepSeek Harness and an existing metered relay."""

import os
from pathlib import Path

from dsh_sdk_bridge import DeepSeekSDKBridge
from rubric_gen.cli import main
from rubric_gen.runtime.agents.deepseek_harness_sessions import set_bridge_factory
from rubric_gen.runtime.integrations import phala, tinker
from rubric_gen.runtime.process_environment import install_controlled_process_environment


def bridge(**options):
    model = options["config"].model
    if tinker.is_tinker_model(model):
        prefix = "TINKER"
    elif model == phala.MODEL:
        prefix = "PHALA"
    else:
        raise ValueError(f"No SDK bridge configured for {model}")
    url = os.environ[f"{prefix}_RELAY_URL"].rstrip("/")
    return DeepSeekSDKBridge(
        workspace=options["workspace"],
        dsh_home=options["dsh_home"],
        evidence_dir=options["turn_dir"] / "native-sdk",
        base_url=url if url.endswith("/v1") else url + "/v1",
        api_key=os.environ[f"{prefix}_RELAY_TOKEN"],
        sandbox_profile=options["sandbox_profile"],
        environment=options["environment"],
        model=model,
        saved_session_id=options["session_id"],
        sdk_site_packages=Path(os.environ["DSH_SITE_PACKAGES"]),
        file_limit_bytes=options["file_limit_bytes"],
    )


if __name__ == "__main__":
    install_controlled_process_environment()
    set_bridge_factory(bridge)
    raise SystemExit(main())
