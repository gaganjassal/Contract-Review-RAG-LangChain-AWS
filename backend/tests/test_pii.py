"""PII redaction: recognizers, token determinism, false-positive filtering, streaming, wrapper."""

import pytest

from app.core.llm import FakeLLM, RedactingLLM
from app.services.pii import TOKEN_RE, MemoryVault, PIIRedactor, StreamRestorer


@pytest.fixture(scope="module")
def redactor():
    return PIIRedactor(MemoryVault(), "test-secret", known_people=lambda: ["Priya Natarajan"])


def test_signatory_lines_are_redacted_and_restored(redactor):
    text = (
        "Signed for Corvane Industries Inc.: Helena Brandt, General Counsel\n"
        "Signed for Skylark Cloud Services Inc.: Tariq Castellano, Chief Executive Officer"
    )
    red = redactor.redact(text)
    assert "Helena Brandt" not in red and "Tariq Castellano" not in red
    assert len(TOKEN_RE.findall(red)) == 2
    # Company names and titles are not personal data and stay readable for the model.
    assert "Skylark Cloud Services Inc." in red and "General Counsel" in red
    assert redactor.restore(red) == text


def test_tokens_are_deterministic_and_keyed(redactor):
    a = redactor.redact("Ask Tariq Castellano.")
    b = redactor.redact("Signed for X: Tariq Castellano, CEO")
    assert TOKEN_RE.findall(a) == TOKEN_RE.findall(b)
    other = PIIRedactor(MemoryVault(), "another-secret")
    assert other.token_for("PERSON", "Tariq Castellano") != redactor.token_for(
        "PERSON", "Tariq Castellano"
    )


def test_known_parties_free_text_people_emails_and_phones(redactor):
    red = redactor.redact(
        "Priya Natarajan's manager, Jonathan Pierce, is at j.pierce@corvane.com or +1 416 967 1111."
    )
    for leaked in ("Priya Natarajan", "Jonathan Pierce", "j.pierce@corvane.com", "416 967 1111"):
        assert leaked not in red
    assert {t.split("_")[0] for t in TOKEN_RE.findall(red)} == {"[PERSON", "[EMAIL", "[PHONE"}


@pytest.mark.parametrize(
    "text",
    [
        "## 2. Deliverables\n\nDeliverables are a project plan.",
        "following the milestone plan in Appendix A.",
        "Elena Varga, Financial Controller",  # the title must not be swallowed
        "Customer shall pay Supplier within 30 days.",
    ],
)
def test_contract_words_are_not_mistaken_for_people(redactor, text):
    red = redactor.redact(text)
    for word in ("Deliverables", "Appendix", "Financial Controller", "Customer", "Supplier"):
        if word in text:
            assert word in red


def test_ner_span_never_crosses_a_line_break(redactor):
    red = redactor.redact("Signed by the Employee: Aiko Matsuda\nDocument Type: EMPLOYMENT")
    assert "Document Type: EMPLOYMENT" in red and "Aiko Matsuda" not in red


def test_stream_restorer_handles_a_token_split_across_deltas(redactor):
    token = redactor.token_for("PERSON", "Tariq Castellano")
    redactor.vault.put(token, "PERSON", "Tariq Castellano")
    s = StreamRestorer(redactor)
    pieces = ["Signed by ", token[:5], token[5:], " for Skylark."]
    out = "".join(s.feed(p) for p in pieces) + s.flush()
    assert out == "Signed by Tariq Castellano for Skylark."


def test_wrapper_keeps_names_away_from_the_model_and_restores_answers(redactor):
    seen = {}

    def responder(system, user):
        seen["user"] = user
        return "It was signed by " + TOKEN_RE.findall(user)[0] + " [doc 1]."

    llm = RedactingLLM(FakeLLM(responder=responder), redactor)
    reply = llm.generate("rules", "Signed for Skylark: Tariq Castellano, CEO. Who signed?")
    assert "Tariq Castellano" not in seen["user"]
    assert reply.text == "It was signed by Tariq Castellano [doc 1]."


def test_wrapper_redacts_chat_turns_and_restores_the_stream(redactor):
    def chat(messages, memory):
        return "Noted: " + TOKEN_RE.findall(messages[-1]["content"])[0] + " is the contact."

    llm = RedactingLLM(FakeLLM(chat_responder=chat), redactor)
    events = list(
        llm.converse_stream(
            [],
            [{"role": "user", "content": "Remember Jonathan Pierce is our contact."}],
            memory=None,
        )
    )
    streamed = "".join(p for k, p in events if k == "text")
    final = next(p for k, p in events if k == "final")
    assert "Jonathan Pierce" in streamed and "Jonathan Pierce" in final.text
    assert "Jonathan Pierce" not in final.request_message["content"]  # what gets stored
