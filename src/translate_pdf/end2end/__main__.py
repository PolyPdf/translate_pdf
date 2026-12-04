import logging
import os
from pathlib import Path

from translate_pdf.shared.config.utils.app_config import load_app_config
from translate_pdf.shared.logging.utils.logging_config import configure_logging

from .model.constant import PROJECT_ROOT
from .model.setup_error import End2EndSetupError
from .utils.dev_mode import require_dev_mode


def main() -> int:
    configure_logging()
    try:
        require_dev_mode()
        config = load_app_config(
            Path(os.environ["E2E_APP_CONFIG"])
            if "E2E_APP_CONFIG" in os.environ
            else PROJECT_ROOT / "app-config.yml"
        )
        require_dev_mode()
        from .runner import run_suite

        report = run_suite(config)
        return 0 if report["passed"] else 1
    except End2EndSetupError as error:
        logging.getLogger(__name__).exception(
            "End-to-end setup failed error_type: %s",
            type(error).__name__,
        )
        return 2
    except Exception as error:
        logging.getLogger(__name__).exception(
            "End-to-end suite failed error_type: %s",
            type(error).__name__,
        )
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
