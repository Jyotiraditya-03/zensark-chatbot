# Tests rag_chain.get_llm()'s provider-selection order: Cerebras (if
# configured) -> Groq (if configured) -> Ollama fallback. Each provider's
# real client is never constructed for real here - only that get_llm()
# picks the right one and falls through correctly when a provider's own
# import/construction fails.
import rag_chain


def _reset_provider_flags(monkeypatch, *, cerebras=False, groq=False):
    monkeypatch.setattr(rag_chain, "USE_CEREBRAS_API", cerebras)
    monkeypatch.setattr(rag_chain, "CEREBRAS_API_KEY", "fake-cerebras-key" if cerebras else "")
    monkeypatch.setattr(rag_chain, "USE_GROQ_API", groq)
    monkeypatch.setattr(rag_chain, "GROQ_API_KEY", "fake-groq-key" if groq else "")


def test_get_llm_uses_cerebras_when_configured(monkeypatch):
    _reset_provider_flags(monkeypatch, cerebras=True, groq=False)

    class FakeChatCerebras:
        def __init__(self, model, api_key, temperature, max_tokens):
            self.model = model

    monkeypatch.setattr("langchain_cerebras.ChatCerebras", FakeChatCerebras)

    llm = rag_chain.get_llm()

    assert isinstance(llm, FakeChatCerebras)
    assert llm.model == rag_chain.CEREBRAS_MODEL


def test_get_llm_prefers_cerebras_over_groq_when_both_configured(monkeypatch):
    _reset_provider_flags(monkeypatch, cerebras=True, groq=True)

    class FakeChatCerebras:
        def __init__(self, **kwargs):
            pass

    def fail_if_called(*args, **kwargs):
        raise AssertionError("Groq must not be constructed when Cerebras succeeds")

    monkeypatch.setattr("langchain_cerebras.ChatCerebras", FakeChatCerebras)
    monkeypatch.setattr("langchain_groq.ChatGroq", fail_if_called)

    llm = rag_chain.get_llm()

    assert isinstance(llm, FakeChatCerebras)


def test_get_llm_falls_back_to_groq_when_cerebras_construction_fails(monkeypatch):
    # Regression-shaped test for the fallback chain: a Cerebras-side failure
    # (bad key, import error, etc.) must not take the whole app down with
    # it - it should fall through to the next configured provider exactly
    # like the pre-existing Groq -> Ollama fallback already does.
    _reset_provider_flags(monkeypatch, cerebras=True, groq=True)

    def fake_cerebras_ctor(**kwargs):
        raise RuntimeError("simulated Cerebras construction failure")

    class FakeChatGroq:
        def __init__(self, **kwargs):
            pass

    monkeypatch.setattr("langchain_cerebras.ChatCerebras", fake_cerebras_ctor)
    monkeypatch.setattr("langchain_groq.ChatGroq", FakeChatGroq)

    llm = rag_chain.get_llm()

    assert isinstance(llm, FakeChatGroq)


def test_get_llm_falls_back_to_ollama_when_no_cloud_provider_configured(monkeypatch):
    _reset_provider_flags(monkeypatch, cerebras=False, groq=False)

    llm = rag_chain.get_llm()

    assert type(llm).__name__ == "ChatOllama"
