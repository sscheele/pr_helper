from __future__ import annotations

import json
import os
import re
from pathlib import Path

import yaml

from .schema import AppConfig


def _expand_env_vars(text: str) -> str:
    """Replace ${VAR_NAME} placeholders with environment variable values."""
    def replace(match: re.Match) -> str:
        var = match.group(1)
        val = os.environ.get(var)
        if val is None:
            raise ValueError(f"Required environment variable not set: {var!r}")
        return val

    return re.sub(r"\$\{([^}]+)\}", replace, text)


def load_config(config_path: str, debug: bool = False) -> AppConfig:
    """Load and validate configuration from a YAML file."""
    path = Path(config_path)
    if not path.exists():
        raise FileNotFoundError(f"Config file not found: {config_path!r}")

    raw_text = path.read_text()
    expanded_text = _expand_env_vars(raw_text)
    data = yaml.safe_load(expanded_text)

    if data is None:
        raise ValueError("Config file is empty")

    config = AppConfig.model_validate(data)
    config = config.model_copy(update={"debug": debug})
    return config


def load_identity_map(identity_map_path: str) -> dict[str, str]:
    """Load github_login → slack_user_id mapping from JSON."""
    path = Path(identity_map_path)
    if not path.exists():
        return {}
    with open(path) as f:
        data = json.load(f)
    if not isinstance(data, dict):
        raise ValueError(f"Identity map must be a JSON object, got: {type(data)}")
    return {str(k): str(v) for k, v in data.items()}
