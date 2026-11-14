import os
import re

from ..model.constant import API_KEY_ENVIRONMENT_PATTERN


def resolve_api_key(value: object, setting_path: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{setting_path} must be a non-empty string or null")
    reference = re.fullmatch(API_KEY_ENVIRONMENT_PATTERN, value.strip())
    if reference is None:
        if "${" in value:
            raise ValueError(
                f"{setting_path} must use a complete ${{VARIABLE}} reference"
            )
        return value.strip()
    name = reference.group(1)
    resolved = os.environ.get(name)
    if resolved is None or not resolved.strip():
        raise ValueError(
            f"Environment variable {name} required by {setting_path} is unset"
        )
    return resolved.strip()
