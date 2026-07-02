from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, List, Optional

from pypdf import PdfReader


@dataclass(frozen=True)
class StatementSignature:
    """Detection rules for a specific statement type."""

    name: str
    all_keywords: Iterable[str]
    any_keywords: Iterable[str] = ()

    def matches(self, text: str) -> bool:
        text_lower = text
        if self.any_keywords:
            if not any(kw in text_lower for kw in self.any_keywords):
                return False
        return all(kw in text_lower for kw in self.all_keywords)


class StatementFactory:
    """
    Inspect a PDF once and determine which statement processor should handle it.
    """

    _SIGNATURES: List[StatementSignature] = [
        StatementSignature(
            name="fidelity_visa",
            all_keywords=("fidelity® rewards visa signature® card",),
        ),
        StatementSignature(
            name="fidelity_brokerage",
            all_keywords=("investment report",),
            any_keywords=("fidelity investments", "portfolio value"),
        ),
        StatementSignature(
            name="chase_amazon_visa",
            all_keywords=("www.chase.com/amazon",),
        ),
        StatementSignature(
            name="td_waterhouse_roth",
            all_keywords=("td waterhouse bank custodian", "roth ira"),
        ),
        StatementSignature(
            name="td_waterhouse_traditional",
            all_keywords=("td waterhouse bank custodian",),
            any_keywords=("traditional ira", "ira summary"),
        ),
        StatementSignature(
            name="td_waterhouse_brokerage",
            all_keywords=("td waterhouse", "brokerage statement"),
        ),
    ]

    @classmethod
    def detect(cls, file_path: str) -> Optional[str]:
        """
        Return the name of the processor to use for the given PDF, or None if unknown.
        """
        text = cls._extract_text(file_path)
        if not text:
            return None
        for signature in cls._SIGNATURES:
            if signature.matches(text):
                return signature.name
        return None

    @staticmethod
    def _extract_text(file_path: str) -> str:
        pdf_path = Path(file_path)
        if not pdf_path.is_file():
            return ""
        snippets: List[str] = []
        with pdf_path.open("rb") as handle:
            reader = PdfReader(handle)
            for page in reader.pages:
                page_text = page.extract_text() or ""
                if page_text:
                    snippets.append(page_text.lower())
        return "\n".join(snippets)
