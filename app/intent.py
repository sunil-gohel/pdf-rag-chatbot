"""Spot summary-style questions, which plain similarity search handles badly.

"What is this document about?" has no specific words to match, so the intro
page can score below the relevance floor. And "Summarize the history of
France" scores as high as a real summary question, because words like
"summarize" dominate the embedding. So summary questions are split into:

- overview: about the whole document ("List the key points"). Retrieve more
  chunks, always include each PDF's opening, and use a low floor.
- topic summary: about one subject ("Summarize the safety rules"). Check that
  the subject itself is in the PDFs before answering.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

_SUMMARY = re.compile(
    r"\b(?:summari[sz]e|summary|overview|tl;?dr|takeaways?|highlights?"
    r"|(?:key|main) (?:points?|ideas?|topics?|takeaways?|facts)"
    r"|important (?:dates|numbers|facts|points|details))\b",
    re.IGNORECASE,
)
# "What is this about?", "What's the document about?" -- but not "What is the iPhone about?"
_ABOUT_DOCUMENT = re.compile(
    r"\bwhat(?:'s|\s+is|\s+are)\s+"
    r"(?:this|it|(?:the|these|this|my|uploaded)\s+(?:documents?|pdfs?|files?|papers?|texts?))"
    r"\s+(?:all\s+)?about\b",
    re.IGNORECASE,
)
# Words that carry the "summarize this" request rather than a subject.
_FILLER = set(
    """
    summarize summarise summary summaries overview tldr tl dr takeaway takeaways highlight highlights
    key main point points idea ideas topic topics fact facts important dates date numbers number details
    list give show tell me us an a the of this that these those it its document documents pdf pdfs file
    files paper papers text texts what whats what's is are was were about in on for to from and or all
    please can could you quick quickly short brief briefly uploaded my your some any mentioned
    """.split()
)

Kind = Literal["question", "overview", "topic_summary"]


@dataclass(frozen=True)
class QueryPlan:
    kind: Kind
    topic: str = ""


def plan_query(question: str) -> QueryPlan:
    if not (_SUMMARY.search(question) or _ABOUT_DOCUMENT.search(question)):
        return QueryPlan("question")
    words = re.findall(r"[a-z0-9]+(?:'[a-z]+)?", question.lower())
    topic = " ".join(w for w in words if w not in _FILLER)
    return QueryPlan("topic_summary", topic) if topic else QueryPlan("overview")
