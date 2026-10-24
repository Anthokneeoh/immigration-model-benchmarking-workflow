import pytest
from fastapi.testclient import TestClient
from app.core.config import Settings
from app.main import create_app
from app.services.persistence import MemoryRepository


class FakeAdapter:
    def __init__(self, output=None, error=None):
        self.output = output if output is not None else '{"summary":"Review required","established_facts":[],"inferences":[],"missing_information":[],"contradictions":[],"risks_or_limitations":[],"recommended_actions":[],"human_review_questions":[],"next_question":null,"uncertainty_notes":[]}'
        self.error = error
        self.calls = []
        self.finish_reason = "stop"
        self.refusal = None
        self.reasoning_present = False
    async def complete(self, **kwargs):
        self.calls.append(kwargs)
        if self.error: raise self.error
        from app.providers.base import ProviderReply
        return ProviderReply(self.output, 10, 20, self.finish_reason, self.refusal, reasoning_present=self.reasoning_present)


@pytest.fixture
def test_context():
    settings = Settings(environment="test", api_token="test-token", openrouter_api_key="fake", novita_api_key="fake", feedback_hmac_secret="secret-value")
    repo = MemoryRepository()
    openrouter, novita = FakeAdapter(), FakeAdapter()
    app = create_app(settings, repo, {"openrouter":openrouter,"novita":novita})
    return TestClient(app), repo, openrouter, novita


@pytest.fixture
def auth_headers():
    return {"Authorization":"Bearer test-token"}
