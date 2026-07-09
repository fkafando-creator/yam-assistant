"""Fixtures communes : assistant isolé (base d'état temporaire + faux LLM)."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))


class FakeProvider:
    """Faux LLM : rejoue des réponses programmées et enregistre les appels."""

    def __init__(self, answers=None):
        self.answers = list(answers or [])
        self.calls = []  # [(system_prompt, history, message)]

    def generate(self, system_prompt, history, message):
        self.calls.append((system_prompt, list(history), message))
        return self.answers.pop(0) if self.answers else "Réponse de test."


@pytest.fixture
def fake_provider():
    return FakeProvider()


@pytest.fixture
def assistant(tmp_path, fake_provider):
    from assistant.engine import ZamaAssistant
    return ZamaAssistant(
        provider=fake_provider,
        user_db_path=tmp_path / "absent-yam.db",  # pas de contexte client
        state_db_path=tmp_path / "state.sqlite",
    )
