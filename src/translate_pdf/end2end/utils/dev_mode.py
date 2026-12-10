import os

from ..model.setup_error import End2EndSetupError


def require_dev_mode() -> None:
    value = os.environ.get("DEV_MODE")
    if value is None or value.lower() != "true":
        raise End2EndSetupError(
            "End-to-end benchmarks are disabled. Set DEV_MODE=True to enable them."
        )
