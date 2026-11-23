"""Conversational RAG over a legal matter.

One chat turn:
  1. contextualize   follow-up -> standalone question (RunnableBranch + trim_messages)
  2. retrieve        advanced pipeline on the standalone question (comparisons decomposed)
  3. skill pack      routed per question, placed in the *user* message (keeps the cache prefix)
  4. converse        Claude streams the answer; it may read/write matter memory (Memory Tool);
                     server-side clearing + compaction keep a long history affordable
  5. verify          CoVe on the finished draft; corrections are shown as a separate event
  6. persist         raw messages appended unchanged; a readable turn row for the UI

The stored history is append-only. Rewriting or trimming it would break prompt caching and the
model's own reasoning blocks, so long conversations are shortened by the API (compaction), not
by us. The one client-side trim is in step 1, a separate cheap call that only needs recent turns.

Events (each becomes one Server-Sent Event):
  session  {session_id, matter_id}
  context  {standalone_question, skill, sub_questions, retrieved}
  token    {text}
  memory   {command, path, ok}
  verified {revised, answer, verification}
  done     {answer, refused, citations, usage, turn}
"""

from __future__ import annotations

from collections.abc import Iterator

from app.agents.prompts import build_user
from app.agents.query import build_contextualizer
from app.agents.rag_chain import pipeline_fetcher
from app.agents.skills import route_skill
from app.agents.verification import VerificationReport, verify_answer
from app.core.config import Settings
from app.core.llm import AnswerLLM, ConverseResult, System, Usage
from app.core.tracing import traced
from app.services.citations import REFUSAL_MESSAGE, is_refusal, resolve_citations
from app.services.conversations import ConversationStore
from app.services.memory import MatterMemory
from app.services.retrieval import RetrievalOptions, RetrievalPipeline

CORRECTION_NOTE = (
    "Note: after a fact check, your previous answer was corrected to:\n{answer}\n"
    "Treat the corrected version as what you told the user."
)


class ChatService:
    def __init__(
        self,
        pipeline: RetrievalPipeline,
        llm: AnswerLLM,
        conversations: ConversationStore,
        settings: Settings,
        system: System,
    ) -> None:
        self.pipeline = pipeline
        self.llm = llm
        self.conversations = conversations
        self.settings = settings
        self.system = system
        self.contextualizer = build_contextualizer(llm, settings.history_tokens_for_rewrite)

    @traced("chat_turn")
    def stream_turn(
        self,
        *,
        question: str,
        session_id: str | None,
        matter_id: str | None,
        opts: RetrievalOptions,
        verify: bool,
    ) -> Iterator[tuple[str, dict]]:
        if session_id is None:
            session_id = self.conversations.create_session(matter_id or "default")
        session = self.conversations.get_session(session_id)
        matter = session["matter_id"]
        yield ("session", {"session_id": session_id, "matter_id": matter})

        turns = self.conversations.turns(session_id)
        standalone = self.contextualizer.invoke({"question": question, "history": turns})
        retrieved = pipeline_fetcher(self.pipeline, opts, self.llm)(standalone)
        docs = retrieved["docs"]
        skill = route_skill(standalone, self.llm, opts.filters.doc_type)
        yield (
            "context",
            {
                "standalone_question": standalone,
                "skill": {"name": skill.skill.name, "method": skill.method},
                "sub_questions": retrieved["sub_questions"],
                "retrieved": [
                    {
                        "chunk_id": d.metadata["chunk_id"],
                        "clause_heading": d.metadata["clause_heading"],
                    }
                    for d in docs
                ],
            },
        )

        notes = []
        if standalone != question:
            notes.append(f"(Search used the standalone question: {standalone})")
        if turns and (turns[-1].get("verification") or {}).get("revised"):
            notes.append(CORRECTION_NOTE.format(answer=turns[-1]["answer"]))
        user_msg = {
            "role": "user",
            "content": build_user(question, docs, skill.skill.render(), "\n".join(notes)),
        }

        memory = MatterMemory(self.conversations, matter)
        history = self.conversations.messages(session_id)
        result: ConverseResult | None = None
        for kind, payload in self.llm.converse_stream(
            self.system, [*history, user_msg], memory=memory
        ):
            if kind == "text":
                yield ("token", {"text": payload})
            elif kind == "memory":
                yield ("memory", payload)
            elif kind == "final":
                result = payload
        assert result is not None

        draft = result.text
        report = VerificationReport(checked=False, answer=draft)
        if verify and not is_refusal(draft):
            report = verify_answer(self.llm, draft, docs)
            if report.checked:
                yield (
                    "verified",
                    {
                        "revised": report.revised,
                        "answer": report.answer,
                        "verification": report.as_dict(),
                    },
                )

        answer = report.answer
        citations, invalid = resolve_citations(answer, docs)
        grounded = bool(citations) or "[memory]" in answer or result.memory_writes > 0
        refused = is_refusal(answer) or not grounded
        usage = Usage().add(result.usage).add(report.usage)
        final_answer = REFUSAL_MESSAGE if refused else answer

        # Store the user message *as sent* (PII-redacted), never the original: the history must
        # match what the model saw, and it must not hold personal data.
        turn_no = self.conversations.append_turn(
            session_id,
            [result.request_message or user_msg, *result.new_messages],
            {
                "question": question,
                "standalone_question": standalone,
                "answer": final_answer,
                "refused": refused,
                "skill": skill.skill.name,
                "citations": [] if refused else citations,
                "verification": report.as_dict(),
                "usage": usage.as_dict(),
            },
        )
        yield (
            "done",
            {
                "turn": turn_no,
                "answer": final_answer,
                "refused": refused,
                "citations": [] if refused else citations,
                "invalid_citations": invalid,
                "memory_writes": result.memory_writes,
                "usage": usage.as_dict(),
            },
        )
