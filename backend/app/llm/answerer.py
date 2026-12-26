"""Brief wording. The verdict is decided by rules in the supervisor; this module only phrases the summary.

* ExtractiveBriefWriter (default, offline): returns the supervisor's sentence unchanged.
* AzureBriefWriter (flag FF_AZURE_CHAT_ENABLED=true): an Azure OpenAI chat deployment through LangChain.
  It may rewrite the sentence for readability, but it is instructed to keep the verdict and to use only the
  supplied statements. A failure falls back to the original sentence, so a model outage never changes a verdict.
"""

from __future__ import annotations

import os
from typing import Protocol


class BriefWriter(Protocol):
    model_id: str

    def phrase(self, summary: str, statements: list[str]) -> str: ...


class ExtractiveBriefWriter:
    model_id = "extractive-local"

    def phrase(self, summary: str, statements: list[str]) -> str:
        return summary


class AzureBriefWriter:
    SYSTEM = (
        "You rewrite one claims recommendation for a claims professional. Keep the verdict word exactly as given. "
        "Use only the supplied statements. Do not add facts, amounts or dates. One sentence."
    )

    def __init__(self):
        from langchain_openai import AzureChatOpenAI

        endpoint = os.getenv("AZURE_OPENAI_ENDPOINT")
        api_key = os.getenv("AZURE_OPENAI_API_KEY")
        if not endpoint or not api_key:
            raise RuntimeError("FF_AZURE_CHAT_ENABLED requires AZURE_OPENAI_ENDPOINT and AZURE_OPENAI_API_KEY")
        self.model_id = os.getenv("AZURE_CHAT_DEPLOYMENT", "gpt-4o-mini")
        self._llm = AzureChatOpenAI(azure_endpoint=endpoint, api_key=api_key,
                                    api_version=os.getenv("AZURE_OPENAI_API_VERSION", "2024-10-21"),
                                    azure_deployment=self.model_id, temperature=0)

    def phrase(self, summary: str, statements: list[str]) -> str:
        from langchain_core.messages import HumanMessage, SystemMessage

        try:
            text = self._llm.invoke([
                SystemMessage(content=self.SYSTEM),
                HumanMessage(content=f"Recommendation: {summary}\nStatements:\n- " + "\n- ".join(statements)),
            ])
            return str(text.content).strip() or summary
        except Exception:  # noqa: BLE001 - any model failure keeps the rule-based sentence
            return summary


def build_answerer(flags: dict[str, bool]) -> BriefWriter:
    if flags.get("azure_chat_enabled"):
        return AzureBriefWriter()
    return ExtractiveBriefWriter()
