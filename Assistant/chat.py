"""Chat with the FinNova assistant in the terminal.

    python chat.py                 # interactive
    python chat.py "What is the daily limit?"   # one question
"""

import sys

from finnova_assistant.errors import AssistantUnavailable
from finnova_assistant.rag import FinNovaAssistant


def print_answer(answer, show_all_sources=False):
    print(f"\nFinNova: {answer.answer}\n")
    shown = [s for s in answer.sources if s["cited"] or show_all_sources] or answer.sources
    for s in shown:
        section = f" > {s['section']}" if s["section"] else ""
        print(f"  [{s['number']}] {s['document']}{section}  (relevance {s['relevance']:.2f})")
    print(f"  ({answer.model}, {answer.duration_ms / 1000:.1f} s)\n")


def main():
    assistant = FinNovaAssistant()
    s = assistant.settings
    print(f"FinNova assistant ({s.llm_model}, embeddings {s.embedding_model}). Empty line or Ctrl+C to quit.")

    def ask(question):
        try:
            print_answer(assistant.ask(question))
            return True
        except AssistantUnavailable as e:
            print(f"\n{e}\n")
            return False

    if len(sys.argv) > 1:                       # one question from the command line
        return 0 if ask(" ".join(sys.argv[1:])) else 1

    try:
        while True:
            question = input("You: ").strip()
            if not question or not ask(question):
                break
    except (KeyboardInterrupt, EOFError):
        print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
