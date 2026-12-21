import re

from rapidfuzz import fuzz

from busc.models import SearchMode, SearchResult
from busc.text import fold_accents, normalize, tokens


def strip_outer_quotes(text: str) -> str:
    t = text.strip()
    if len(t) >= 2 and t[0] == '"' and t[-1] == '"':
        return t[1:-1]
    return t


def shape_query(text: str, mode: SearchMode) -> str:
    t = text.strip()
    if mode is SearchMode.STRICT:
        return f'"{strip_outer_quotes(t)}"'
    if mode is SearchMode.WORD:
        return " ".join(f'"{p}"' for p in t.split())
    return t


def score_result(
    query: str,
    result: SearchResult,
    mode: SearchMode,
    fuzzy_threshold: int = 80,
) -> float | None:
    raw = strip_outer_quotes(query) if mode is SearchMode.STRICT else query
    q = normalize(raw)
    if not q:
        return 0.0 if mode is SearchMode.BROAD else None
    text = normalize(f"{result.title} {result.snippet}")
    match mode:
        case SearchMode.BROAD:
            return 0.0
        case SearchMode.STRICT:
            return 1.0 if re.search(rf"(?<!\w){re.escape(q)}(?!\w)", text) else None
        case SearchMode.SUBSTR:
            return 1.0 if q in text else None
        case SearchMode.WORD:
            qt = set(tokens(fold_accents(q)))
            tt = set(tokens(fold_accents(text)))
            return 1.0 if qt and qt <= tt else None
        case SearchMode.FUZZY:
            qt = tokens(fold_accents(q))
            tt = tokens(fold_accents(text))
            if not qt or not tt:
                return None
            best_scores: list[float] = []
            for tok in qt:
                best = max(fuzz.ratio(tok, word) for word in tt)
                if best < fuzzy_threshold:
                    return None
                best_scores.append(float(best))
            return sum(best_scores) / len(best_scores) / 100.0
