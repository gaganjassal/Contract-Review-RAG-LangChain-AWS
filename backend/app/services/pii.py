"""PII redaction before any text reaches the LLM (Microsoft Presidio + a token vault).

What counts as PII here: **people**. Signatories, employees, any other personal name, emails and
phone numbers. Company names are not personal data and the model needs them to answer, so they
stay. Corvane's own legal team is the user; the model provider is the third party we protect.

How it works (pseudonymisation, reversible):

    "Signed for Skylark: Tariq Castellano, CEO"
        -> Presidio finds PERSON "Tariq Castellano"
        -> token = [PERSON_<HMAC-6>]  (same name -> same token, every time)
        -> vault row: token -> "Tariq Castellano"      (Postgres, never leaves our database)
        -> the LLM sees "Signed for Skylark: [PERSON_9C41B2], CEO"
        -> the answer comes back with the token, and we swap the real name back in for display

Deterministic tokens matter: the same person gets the same token in every request, so a chat
history, the model's memory files and follow-up questions stay consistent - and none of them
ever contain the real name. The HMAC key stops anyone reversing a token by guessing names.

Recognizers (most specific first):
- SignatoryRecognizer  names on "Signed for X: <name>" / "Signed by the Employee: <name>" lines
- known parties        deny-list of individuals who are contract parties (employment agreements)
- spaCy NER PERSON     everyone else (en_core_web_sm)
- built-in             EMAIL_ADDRESS, PHONE_NUMBER
"""

from __future__ import annotations

import functools
import hashlib
import hmac
import logging
import re
import threading
from collections.abc import Callable, Iterable
from typing import Protocol

log = logging.getLogger(__name__)

ENTITIES = ("PERSON", "EMAIL_ADDRESS", "PHONE_NUMBER")
_TYPE_TAG = {"PERSON": "PERSON", "EMAIL_ADDRESS": "EMAIL", "PHONE_NUMBER": "PHONE"}
TOKEN_RE = re.compile(r"\[(?:PERSON|EMAIL|PHONE)_[0-9A-F]{6}\]")
_SIGNATORY = re.compile(
    r"Signed (?:for [^:\n]{2,80}|by the Employee):\s*"
    r"(?P<name>[A-Z][a-zA-Z'-]+(?: [A-Z][a-zA-Z'-]+){1,3})"
)
# Words spaCy sometimes tags as PERSON in contract text that are not people.
ALLOW = {
    "customer",
    "supplier",
    "employee",
    "company",
    "corvane",
    "corvane industries",
    "corvane industries inc.",
    "general counsel",
    "source code escrow",
    "scea",
}


class Vault(Protocol):
    def put(self, token: str, entity: str, value: str) -> None: ...
    def get_many(self, tokens: Iterable[str]) -> dict[str, str]: ...


class PostgresVault:
    """token -> original value, in our own database. The only place real names are kept."""

    def __init__(self, database_url: str) -> None:
        self.database_url = database_url

    def init_schema(self) -> None:
        import psycopg

        with psycopg.connect(self.database_url) as conn:
            conn.execute(
                "CREATE TABLE IF NOT EXISTS pii_tokens ("
                " token TEXT PRIMARY KEY, entity TEXT NOT NULL, value TEXT NOT NULL,"
                " created_at TIMESTAMPTZ NOT NULL DEFAULT now())"
            )

    def put(self, token: str, entity: str, value: str) -> None:
        import psycopg

        with psycopg.connect(self.database_url) as conn:
            conn.execute(
                "INSERT INTO pii_tokens (token, entity, value) VALUES (%s, %s, %s) "
                "ON CONFLICT (token) DO NOTHING",
                (token, entity, value),
            )

    def get_many(self, tokens: Iterable[str]) -> dict[str, str]:
        import psycopg

        tokens = list(tokens)
        if not tokens:
            return {}
        with psycopg.connect(self.database_url) as conn:
            rows = conn.execute(
                "SELECT token, value FROM pii_tokens WHERE token = ANY(%s)", (tokens,)
            ).fetchall()
        return dict(rows)


class MemoryVault:
    """In-process vault for unit tests."""

    def __init__(self) -> None:
        self.data: dict[str, str] = {}

    def put(self, token: str, entity: str, value: str) -> None:
        self.data[token] = value

    def get_many(self, tokens: Iterable[str]) -> dict[str, str]:
        return {t: self.data[t] for t in tokens if t in self.data}


class PIIRedactor:
    def __init__(
        self,
        vault: Vault,
        secret: str,
        known_people: Callable[[], list[str]] | None = None,
        model: str = "en_core_web_sm",
    ) -> None:
        self.vault = vault
        self._key = secret.encode()
        self._known_people = known_people or (lambda: [])
        self._model = model
        self._analyzer = None
        self._party_names: tuple[str, ...] = ()
        self._lock = threading.Lock()

    # ------------------------------------------------------------------ engine
    def _engine(self):
        with self._lock:
            if self._analyzer is None:
                from presidio_analyzer import AnalyzerEngine

                analyzer = AnalyzerEngine(
                    nlp_engine=_nlp_engine(self._model), supported_languages=["en"]
                )
                analyzer.registry.add_recognizer(_signatory_recognizer())
                self._analyzer = analyzer
            names = tuple(sorted(set(self._known_people())))
            if names != self._party_names:
                from presidio_analyzer import PatternRecognizer

                self._analyzer.registry.remove_recognizer("KnownPartyRecognizer")
                if names:
                    self._analyzer.registry.add_recognizer(
                        PatternRecognizer(
                            supported_entity="PERSON",
                            name="KnownPartyRecognizer",
                            deny_list=list(names),
                            deny_list_score=1.0,
                        )
                    )
                self._party_names = names
            return self._analyzer

    def token_for(self, entity: str, value: str) -> str:
        digest = hmac.new(self._key, f"{entity}:{value.strip().lower()}".encode(), hashlib.sha256)
        return f"[{_TYPE_TAG[entity]}_{digest.hexdigest()[:6].upper()}]"

    # ------------------------------------------------------------------ API
    def redact(self, text: str) -> str:
        if not text or not text.strip():
            return text
        # 0.3: Presidio scores a phone number with no nearby context word at 0.4. NER name
        # guesses are filtered by shape below, so the low threshold doesn't let noise through.
        results = self._engine().analyze(
            text=text, language="en", entities=list(ENTITIES), score_threshold=0.3
        )
        candidates = []
        for r in results:
            start, end = r.start, r.end
            if r.entity_type == "PERSON" and r.score < 1.0:
                # A statistical NER guess: trust it only if it looks like a personal name.
                span = _clean_ner_person(text, start, end)
                if span is None:
                    continue
                start, end = span
            value = text[start:end].strip()
            if value.lower() in ALLOW or TOKEN_RE.fullmatch(value):
                continue
            candidates.append((start, end, r.entity_type, r.score))
        spans = _non_overlapping(candidates)
        out = text
        for start, end, entity, _ in sorted(spans, reverse=True):
            value = text[start:end]
            token = self.token_for(entity, value)
            self.vault.put(token, entity, value)
            out = out[:start] + token + out[end:]
        return out

    def restore(self, text: str) -> str:
        tokens = set(TOKEN_RE.findall(text or ""))
        if not tokens:
            return text
        found = self.vault.get_many(tokens)
        return TOKEN_RE.sub(lambda m: found.get(m.group(0), m.group(0)), text)

    def restore_obj(self, obj):
        """Restore tokens inside nested JSON (dicts / lists / strings)."""
        if isinstance(obj, str):
            return self.restore(obj)
        if isinstance(obj, list):
            return [self.restore_obj(x) for x in obj]
        if isinstance(obj, dict):
            return {k: self.restore_obj(v) for k, v in obj.items()}
        return obj


class StreamRestorer:
    """Restores tokens in a token stream, where a token like [PERSON_9C41B2] may be split
    across two deltas. Holds back text from an unclosed '[' until it can decide."""

    def __init__(self, redactor: PIIRedactor) -> None:
        self.redactor = redactor
        self._buf = ""

    def feed(self, delta: str) -> str:
        self._buf += delta
        cut = self._buf.rfind("[")
        if cut != -1 and "]" not in self._buf[cut:] and len(self._buf) - cut <= 16:
            ready, self._buf = self._buf[:cut], self._buf[cut:]
        else:
            ready, self._buf = self._buf, ""
        return self.redactor.restore(ready)

    def flush(self) -> str:
        ready, self._buf = self._buf, ""
        return self.redactor.restore(ready)


_NAME_SHAPE = re.compile(r"^[A-Z][a-z'-]+(?: [A-Z][a-z'-]+){1,3}$")
# Capitalised contract words spaCy's small model sometimes tags as people (measured on the corpus:
# "Deliverables", "Appendix A.", "Financial Controller", "Counsel Signed").
_NOT_NAMES = {
    "agreement",
    "appendix",
    "clause",
    "schedule",
    "deliverables",
    "document",
    "type",
    "signed",
    "counsel",
    "controller",
    "officer",
    "director",
    "manager",
    "engineer",
    "analyst",
    "lead",
    "head",
    "vice",
    "president",
    "chief",
    "customer",
    "supplier",
    "employee",
    "company",
    "financial",
    "legal",
    "general",
    "operations",
    "procurement",
    "services",
    "statement",
}


def _clean_ner_person(text: str, start: int, end: int) -> tuple[int, int] | None:
    """Clip an NER span at the first line break and accept it only if it is shaped like a
    2-4 word personal name with no common contract words."""
    span = text[start:end]
    cut = span.find("\n")
    if cut != -1:
        span, end = span[:cut], start + cut
    stripped = span.strip().rstrip(".,;:")
    if not _NAME_SHAPE.match(stripped):
        return None
    if any(w.lower() in _NOT_NAMES for w in stripped.split()):
        return None
    lead = span.find(stripped)
    return start + lead, start + lead + len(stripped)


@functools.lru_cache(maxsize=2)
def _nlp_engine(model: str):
    """Loading spaCy is the slow part (~1-2 s); share one engine per process."""
    from presidio_analyzer.nlp_engine import NlpEngineProvider

    return NlpEngineProvider(
        nlp_configuration={
            "nlp_engine_name": "spacy",
            "models": [{"lang_code": "en", "model_name": model}],
        }
    ).create_engine()


def signatories_in(text: str) -> list[str]:
    """Names on signature lines - used to build the known-people list from the library."""
    return [m.group("name") for m in _SIGNATORY.finditer(text)]


def _non_overlapping(spans):
    """Keep the highest-scoring (then longest) span wherever recognizers overlap."""
    kept: list[tuple[int, int, str, float]] = []
    for s in sorted(spans, key=lambda s: (-s[3], -(s[1] - s[0]))):
        if all(s[1] <= k[0] or s[0] >= k[1] for k in kept):
            kept.append(s)
    return kept


def _signatory_recognizer():
    from presidio_analyzer import EntityRecognizer, RecognizerResult

    class SignatoryRecognizer(EntityRecognizer):
        def __init__(self) -> None:
            super().__init__(supported_entities=["PERSON"], name="SignatoryRecognizer")

        def load(self) -> None:  # nothing to load
            pass

        def analyze(self, text, entities, nlp_artifacts=None):
            return [
                RecognizerResult("PERSON", m.start("name"), m.end("name"), 1.0)
                for m in _SIGNATORY.finditer(text)
            ]

    return SignatoryRecognizer()
