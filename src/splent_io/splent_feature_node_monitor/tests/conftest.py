import pytest
from splent_framework.fixtures.fixtures import *  # noqa: F401,F403


@pytest.fixture(autouse=True)
def in_spanish(test_app, monkeypatch):
    """These tests read the pages in Spanish, the language their product
    serves them in. Any other product may speak another, so they say it
    themselves."""
    supported = list(test_app.config.get("BABEL_SUPPORTED_LOCALES") or ["en"])
    if "es" not in supported:
        monkeypatch.setitem(
            test_app.config, "BABEL_SUPPORTED_LOCALES", [*supported, "es"]
        )
    monkeypatch.setitem(test_app.config, "BABEL_DEFAULT_LOCALE", "es")
