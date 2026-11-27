"""Immutable Chroma snapshots. A single atomic pointer publishes a completed refresh."""
import json
import os
import re
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path
from uuid import uuid4

import numpy as np
from filelock import FileLock
from rank_bm25 import BM25Okapi

from app.rag.sources import collect, digest, now, registry

DEFAULT_CUTOFF = 0.5  # sigmoid cross-encoder output; CLI calibration replaces this at publication


def read(path, default=None):
    return json.loads(path.read_text("utf-8")) if path.is_file() else default


def atomic(path, data):
    tmp = path.with_suffix("." + uuid4().hex + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, allow_nan=False), encoding="utf-8")
    os.replace(tmp, path)


@lru_cache(maxsize=4)
def models(root, embedding, reranker, offline):
    from sentence_transformers import CrossEncoder, SentenceTransformer
    import torch
    torch.set_num_threads(min(4, torch.get_num_threads()))
    kwargs = {"cache_folder": str(Path(root)/"models"), "device": "cpu", "local_files_only": offline,
              "trust_remote_code": False}
    if offline:
        from huggingface_hub import snapshot_download

        def cached(name):
            if Path(name).is_dir():
                return name
            return snapshot_download(name, cache_dir=kwargs["cache_folder"], local_files_only=True)

        embedding, reranker = cached(embedding), cached(reranker)
    encoder = SentenceTransformer(embedding, **kwargs)
    ranker = CrossEncoder(reranker, activation_fn=torch.nn.Sigmoid(), **kwargs)
    return encoder, ranker


def windows(text, tokenizer, size, overlap):
    marks = tokenizer(text, add_special_tokens=False, return_offsets_mapping=True,
                      truncation=False, verbose=False)["offset_mapping"]
    for start in range(0, len(marks), size-overlap):
        stop = min(start + size, len(marks))
        yield text[marks[start][0]:marks[stop-1][1]]
        if stop == len(marks):
            break


def embed(encoder, texts):
    # MiniLM's 256-token ceiling is shorter than a 500-token evidence chunk.
    # Pool embeddings of all constituent windows so the tail participates in retrieval.
    groups = [list(windows(t, encoder.tokenizer, encoder.max_seq_length-2, 0)) for t in texts]
    vectors = encoder.encode([t for g in groups for t in g], normalize_embeddings=True, show_progress_bar=False)
    result, i = [], 0
    for group in groups:
        mean = vectors[i:i+len(group)].mean(axis=0)
        result.append((mean / max(np.linalg.norm(mean), 1e-12)).tolist())
        i += len(group)
    return result


def db(root):
    import chromadb
    from chromadb.config import Settings
    return chromadb.PersistentClient(path=str(root/"chroma"), settings=Settings(anonymized_telemetry=False))


def signature(s):
    return [s.rag_embedding_model, s.rag_reranker, s.rag_chunk_tokens, s.rag_overlap_tokens, "v1"]


def build(s, rebuild=False):
    root = s.rag_directory
    root.mkdir(parents=True, exist_ok=True)
    with FileLock(str(root/"ingest.lock"), timeout=1):
        old = read(root/"active.json", {})
        previous_docs = read(root/(old.get("name", "none")+".json"), {})
        if s.rag_overlap_tokens >= s.rag_chunk_tokens:
            raise ValueError("Chunk overlap must be smaller than chunk size.")
        docs, states = collect(previous_docs)
        atomic(root/"attempt.json", {"at": now(), "sources": states})
        if not docs:
            raise ValueError("No usable sources were fetched.")
        try:
            encoder, _ = models(str(root), s.rag_embedding_model, s.rag_reranker, True)
        except OSError:
            encoder, _ = models(str(root), s.rag_embedding_model, s.rag_reranker, False)
        client = db(root)
        reusable = old and not rebuild and old["signature"] == signature(s)
        prev = client.get_collection(old["name"], embedding_function=None) if reusable else None
        name = "kb-" + uuid4().hex
        coll = client.create_collection(name, embedding_function=None, metadata={"hnsw:space": "cosine"})
        embedded = 0
        for key, doc in docs.items():
            meta = doc["meta"]
            if prev is not None and previous_docs.get(key, {}).get("meta", {}).get("hash") == meta["hash"]:
                items = prev.get(where={"doc_id": key}, include=["documents","embeddings","metadatas"])
                if items["ids"]:
                    for row in items["metadatas"]:
                        row["retrieved"] = meta["retrieved"]
                    coll.add(**{k:items[k] for k in ("ids","documents","embeddings","metadatas")})
                    continue
            texts, metadata = [], []
            for section, paragraphs in doc["sections"]:
                for passage in windows("\n".join(paragraphs), encoder.tokenizer, s.rag_chunk_tokens, s.rag_overlap_tokens):
                    texts.append(passage)
                    metadata.append({**meta, "section":section})
            for offset in range(0, len(texts), 48):
                batch = texts[offset:offset+48]
                coll.add(ids=[f"{key}-{i}" for i in range(offset, offset+len(batch))],
                         documents=batch, metadatas=metadata[offset:offset+len(batch)], embeddings=embed(encoder,batch))
                embedded += len(batch)
        if not coll.count():
            raise ValueError("No passages were extracted.")
        atomic(root/(name+".json"),docs)
        status = {"name": name, "signature":signature(s), "at":now(), "documents":len(docs),
                  "organizations":sorted({d["meta"]["org"] for d in docs.values()}),
                  "chunks":coll.count(), "embedded":embedded, "sources":states}
        atomic(root/"active.json",status)
        return status


def terms(text):
    return re.findall(r"[a-z0-9]+",text.casefold())


@lru_cache(maxsize=2)
def corpus(root, name):
    coll = db(Path(root)).get_collection(name,embedding_function=None)
    rows = coll.get(include=["documents","metadatas"])
    items = {k:{**m,"text":t,"chunk_id":k} for k,t,m in zip(rows["ids"],rows["documents"],rows["metadatas"],strict=True)}
    return coll, items, BM25Okapi([terms(r["title"]+" "+r["section"]+" "+r["text"]) for r in items.values()])


def retrieve(s, question, *, apply_threshold=True):
    root = s.rag_directory
    active = read(root/"active.json", {})
    if not active or active["signature"] != signature(s):
        return []
    coll, items, bm = corpus(str(root), active["name"])
    enc, ranker = models(str(root), s.rag_embedding_model, s.rag_reranker, True)
    count = min(s.rag_candidates,len(items))
    semantic = coll.query(query_embeddings=embed(enc,[question]),n_results=count,include=[])["ids"][0]
    scores = bm.get_scores(terms(question))
    keys = list(items)
    lexical = [keys[i] for i in np.argsort(-scores)[:count] if scores[i]>0]
    fused = {}
    for ranking in (semantic,lexical):
        for rank,key in enumerate(ranking,1):
            fused[key] = fused.get(key,0) + 1/(60+rank)
    candidates = [items[k] for k in sorted(fused,key=fused.get,reverse=True)[:count]]
    limits = {src["id"]:src.get("max_age_days") for src in registry()}
    candidates = [p for p in candidates if p["doc_id"] in limits and
                  (not limits[p["doc_id"]] or (datetime.now(UTC)-datetime.fromisoformat(p["retrieved"])).days < limits[p["doc_id"]])]
    if not candidates:
        return []
    values = ranker.predict([(question,p["title"]+" — "+p["section"]+"\n"+p["text"]) for p in candidates],
                            show_progress_bar=False)
    calibration = read(root/"calibration.json", {})
    cutoff = calibration.get("threshold", DEFAULT_CUTOFF) if calibration.get("index")==active["name"] else DEFAULT_CUTOFF
    passages, seen = [], set()
    for row,score in sorted(zip(candidates,values,strict=True),key=lambda x:-float(x[1])):
        if apply_threshold and float(score)<cutoff:
            continue
        key = digest(" ".join(row["text"].casefold().split()))
        if key not in seen:
            seen.add(key)
            passages.append({**row,"score":float(score)})
        if len(passages)>=s.rag_evidence_limit:
            break
    return passages

