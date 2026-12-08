import re
from pathlib import Path

KNOWLEDGE_BASE_PATH = Path(__file__).resolve().parent / "knowledge_base.txt"

_STOPWORDS = frozenset({
    "и", "в", "во", "на", "с", "со", "к", "по", "о", "об", "от", "до",
    "за", "из", "у", "не", "ни", "а", "но", "или", "что", "как", "для",
    "при", "без", "под", "над", "про", "это", "все", "так", "же", "ли",
    "бы", "вы", "мы", "он", "она", "они", "я", "ты", "мне", "мой", "моя",
    "ли", "если", "то", "чем", "где", "когда", "сколько", "можно", "нужно",
})


def _tokenize_and_stem(text: str) -> list[str]:
    """Normalize text, strip punctuation, and stem words for Russian matching."""
    cleaned = text.lower().replace("ё", "е")
    words = re.findall(r"[а-яa-z0-9]+", cleaned)
    stems: list[str] = []
    for word in words:
        if word in _STOPWORDS:
            continue
        if len(word) > 3:
            stems.append(word[:4])
        elif len(word) >= 2:
            stems.append(word)
    return stems


def search_knowledge_base(query: str, top_k: int = 2) -> str:
    """Search knowledge_base.txt chunks by stemmed keyword overlap."""
    if not query or not KNOWLEDGE_BASE_PATH.exists():
        return ""

    raw_text = KNOWLEDGE_BASE_PATH.read_text(encoding="utf-8")
    chunks = [chunk.strip() for chunk in raw_text.split("---") if chunk.strip()]
    if not chunks:
        return ""

    query_stems = set(_tokenize_and_stem(query))
    if not query_stems:
        return ""

    scored_chunks: list[tuple[int, int, str]] = []
    for idx, chunk in enumerate(chunks):
        chunk_stems = _tokenize_and_stem(chunk)
        chunk_stem_set = set(chunk_stems)
        unique_matches = len(query_stems & chunk_stem_set)
        if unique_matches > 0:
            total_hits = sum(chunk_stems.count(stem) for stem in query_stems)
            scored_chunks.append((unique_matches, total_hits, chunk))

    if not scored_chunks:
        return ""

    scored_chunks.sort(key=lambda item: (item[0], item[1]), reverse=True)
    top_chunks = [item[2] for item in scored_chunks[:top_k]]
    return "\n\n---\n\n".join(top_chunks)
