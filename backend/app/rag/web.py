"""Fetch a bounded selection of approved articles and cache only extracted text."""
from functools import lru_cache
import re
from threading import Lock
import time

import httpx

from app.rag.sources import AGENT, Fetcher, extract, registry

_FETCH_LOCK = Lock()
_STOPWORDS = set("what which how does can are the and for with from about have help some explain tell more adhd attention deficit hyperactivity disorder".split())


def _terms(text):
    return set(re.findall(r"[a-z]{3,}", text.casefold())) - _STOPWORDS


@lru_cache(maxsize=32)
def _article(source_id, period):
    source = next(row for row in registry() if row["id"] == source_id)
    # Serializing fetches also bounds aggregate host traffic across concurrent chats.
    with _FETCH_LOCK, httpx.Client(timeout=6, headers={"User-Agent": AGENT + "/1.0"}) as client:
        data, resolved = Fetcher(client).fetch(source.get("feed", source["url"]))
        article = extract(source, data, resolved)
    # Keep extracted text in process memory for an hour. HTML is discarded.
    return article


def retrieve_web(settings, question):
    if not settings.rag_web_enabled:
        return []
    sources = [source for source in registry() if source["kind"] != "permission"]
    query_terms = _terms(question)
    ranked = []
    for source in sources:
        description = source["id"] + " " + source["url"] + " " + source.get("topics", "")
        overlap = len(query_terms & _terms(description))
        if overlap:
            ranked.append((overlap, source))
    if not ranked:
        if not re.search(r"\badhd\b|attention deficit", question, re.I):
            return []
        ranked = [(0, source) for source in sources if source["id"] in {"cdc-about", "nimh-adhd"}]
    candidates = []
    for _, source in sorted(ranked, key=lambda pair: -pair[0])[:2]:
        try:
            article = _article(source["id"], int(time.time() // 3600))
        except (httpx.HTTPError, ValueError, StopIteration):
            continue
        for heading, paragraphs in article["sections"]:
            text = " ".join(paragraphs)
            words = text.split()
            for start in range(0, len(words), 240):
                passage = " ".join(words[start:start + 300])
                if len(passage) >= 80:
                    candidates.append({**article["meta"], "section": heading, "text": passage})
    if not candidates:
        return []
    # The same local cross-encoder verifies topical relevance for scraped passages.
    from app.rag.index import models
    try:
        _, ranker = models(str(settings.rag_directory), settings.rag_embedding_model, settings.rag_reranker, True)
    except OSError:
        _, ranker = models(str(settings.rag_directory), settings.rag_embedding_model, settings.rag_reranker, False)
    candidates.sort(key=lambda row: len(query_terms & _terms(row["section"] + " " + row["text"])), reverse=True)
    candidates = candidates[:20]
    scores = ranker.predict([(question, row["title"] + " — " + row["section"] + "\n" + row["text"]) for row in candidates], show_progress_bar=False)
    return [
        {**row, "score": float(score)}
        for row, score in sorted(zip(candidates, scores, strict=True), key=lambda pair: -float(pair[1]))
        if float(score) >= 0.5
    ][:settings.rag_evidence_limit]
