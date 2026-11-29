"""Lexical BM25 retrieval over the student's own documents + published lessons. No embeddings: documented limitation."""
import math
import re
from collections import Counter

from apps.learning.models import DocChunk, Lesson, UploadedDocument

from .nlp import tokens

CHUNK = 700
MIN_SCORE = 1.0


def extract_text(f, kind):
    if kind == "pdf":
        from pypdf import PdfReader
        r = PdfReader(f)
        return "\n\n".join((p.extract_text() or "") for p in r.pages[:200])
    data = f.read() if hasattr(f, "read") else open(f, "rb").read()
    for enc in ("utf-8", "utf-16", "cp1256", "latin-1"):
        try:
            return data.decode(enc)
        except Exception:
            continue
    return ""


def chunk_text(text):
    paras = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    chunks, cur = [], ""
    for p in paras:
        parts = re.split(r"(?<=[.!?؟])\s+", p) if len(p) > CHUNK * 1.5 else [p]
        for s in parts:
            if len(cur) + len(s) + 1 > CHUNK and cur:
                chunks.append(cur.strip())
                cur = ""
            cur += s + "\n"
    if cur.strip():
        chunks.append(cur.strip())
    return chunks


def ingest(doc, text):
    doc.chunks.all().delete()
    cs = chunk_text(text)
    DocChunk.objects.bulk_create([DocChunk(document=doc, owner=doc.owner, index=i, text=c) for i, c in enumerate(cs)])
    doc.text = text[:400000]
    doc.chunk_count = len(cs)
    doc.status = "ready" if cs else "failed"
    doc.error = "" if cs else "No extractable text (scanned PDFs need OCR, which is not implemented)"
    doc.save()


def _bm25(items, query, k, min_score=MIN_SCORE):
    q = list(set(tokens(query)))
    if not q or not items:
        return []
    docs = [Counter(tokens(t)) for _, t in items]
    N = len(items)
    avg = sum(sum(d.values()) for d in docs) / N or 1
    df = Counter(t for d in docs for t in q if t in d)
    res = []
    for (ref, text), d in zip(items, docs):
        dl = sum(d.values())
        score = matched = 0
        for t in q:
            f = d.get(t, 0)
            if f:
                matched += 1
                score += math.log(1 + (N + 1.0) / (df[t] + 0.5)) * (f * 2.2) / (f + 1.2 * (0.25 + 0.75 * dl / avg))
        if score >= min_score and matched >= (1 if len(q) <= 2 else 2):
            res.append((score, ref, text))
    res.sort(key=lambda x: -x[0])
    return res[:k]


def retrieve(user, query, lang="en", k=4, document_id=None):
    """Return [{label, kind, text, ref}] from the user's own documents (never others') and platform lessons."""
    items = []
    chunks = DocChunk.objects.filter(owner=user, document__status="ready", document__hidden=False).select_related("document")
    if document_id:
        chunks = chunks.filter(document_id=document_id)
    for c in chunks[:3000]:
        items.append((("doc", c.document_id, c.document.title, c.index), c.text))
    if not document_id:
        for l in Lesson.objects.select_related("topic")[:500]:
            items.append((("lesson", l.id, l.title(lang), 0), l.body(lang)))
    out = []
    for score, ref, text in _bm25(items, query, k, 0.01 if document_id else MIN_SCORE):
        out.append({"kind": ref[0], "id": ref[1], "label": ref[2] + (f" (part {ref[3]+1})" if ref[0] == "doc" else ""), "text": text[:900], "score": round(score, 2)})
    return out
