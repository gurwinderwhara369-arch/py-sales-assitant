from dataclasses import dataclass
from pathlib import Path
from typing import Any

from utils.conversation import format_conversation

BASE_DIR = Path(__file__).resolve().parents[1]
CONTEXT_DIR = BASE_DIR / "context"


@dataclass(frozen=True)
class AIContext:
    system_prompt: str
    knowledge_base: str
    conversation_examples: str
    conversation: str
    full_context: str


def _read_text_file(path: Path) -> str:
    return path.read_text(encoding="utf-8").strip()


def load_context_files() -> tuple[str, str, str]:
    return (
        _read_text_file(CONTEXT_DIR / "system_prompt.txt"),
        _read_text_file(CONTEXT_DIR / "knowledge_base.md"),
        _read_text_file(CONTEXT_DIR / "conversation_examples.md"),
    )

def build_full_context(messages: list[dict[str, Any]]) -> AIContext:
    system_prompt, knowledge_base, conversation_examples = load_context_files()
    conversation = format_conversation(messages)
    full_context = "\n\n".join(
        [
            system_prompt,
            f"Knowledge Base:\n{knowledge_base}",
            f"Conversation Examples:\n{conversation_examples}",
            f"Current Conversation:\n{conversation}",
        ]
    ).strip()

    return AIContext(
        system_prompt=system_prompt,
        knowledge_base=knowledge_base,
        conversation_examples=conversation_examples,
        conversation=conversation,
        full_context=full_context,
    )


def build_chat_request(messages: list[dict[str, Any]]) -> dict[str, Any]:
    context = build_full_context(messages)
    return {
        "contents": [
            {
                "role": "user",
                "parts": [{"text": context.full_context}],
            }
        ]
    }
