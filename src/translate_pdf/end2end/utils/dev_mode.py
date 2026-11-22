from dotenv import dotenv_values

from ..model.constant import DEV_ENV_PATH
from ..model.setup_error import End2EndSetupError


def require_dev_mode() -> None:
    value = dotenv_values(DEV_ENV_PATH, interpolate=False).get("DEV_MODE")
    if value is None or value.lower() != "true":
        raise End2EndSetupError(
            "End-to-end benchmarks are disabled. Set DEV_MODE=True to enable them."
        )
