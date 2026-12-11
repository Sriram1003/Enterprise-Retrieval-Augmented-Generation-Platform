"""Small, deterministic query plan; no model calls or shared query cache."""

from dataclasses import dataclass
import re
import unicodedata

_WORDS = re.compile(r"[\w][\w./:+#-]*", re.UNICODE)
_STOP = {"a", "an", "and", "are", "by", "do", "for", "how", "in", "is", "of", "on", "or", "the", "to", "what", "when", "where", "which", "who", "why", "with"}
_FOLLOWUP = re.compile(r"^(?:and |what about |how about |does it |is it |tell me more|explain that)", re.I)


@dataclass(frozen=True)
class QueryPlan:
    original: str
    retrieval_query: str
    terms: tuple[str, ...]
    parts: tuple[str, ...]
    ambiguous: bool
    intent: str


def plan_query(query: str, history: list[dict[str, str]] | None = None) -> QueryPlan:
    normalized = " ".join(unicodedata.normalize("NFKC", query).split())
    prior_users = [" ".join(str(m.get("content", "")).split()) for m in (history or []) if m.get("role") == "user"]
    followup = bool(_FOLLOWUP.match(normalized))
    ambiguous = followup and not prior_users
    retrieval = f"{prior_users[-1][:300]} {normalized}" if followup and prior_users else normalized
    terms = tuple(dict.fromkeys(t.casefold() for t in _WORDS.findall(retrieval) if len(t) >= 2 and t.casefold() not in _STOP))
    parts = tuple(p.strip() for p in re.split(r"\s+(?:and|also)\s+|\?\s*", normalized) if p.strip())[:4]
    intent = "comparison" if re.search(r"\b(compare|difference|versus|vs\.?|contrast)\b", normalized, re.I) else "question"
    return QueryPlan(normalized, retrieval, terms, parts, ambiguous, intent)
