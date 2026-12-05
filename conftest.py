"""Keep direct pytest invocations out of the operational workspace."""
from pathlib import Path

import pytest

from tools.run_offline_tests import in_test_workspace, run


@pytest.hookimpl(tryfirst=True)
def pytest_cmdline_main(config):
    if not in_test_workspace():
        return run(config.invocation_params.args, source_cwd=Path(config.invocation_params.dir))
