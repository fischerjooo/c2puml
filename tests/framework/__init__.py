"""Enable pytest diagnostics in the shared fixture helpers."""

import pytest

pytest.register_assert_rewrite(
    "tests.framework.scenarios", "tests.framework.validators"
)
