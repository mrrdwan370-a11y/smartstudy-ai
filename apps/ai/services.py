"""AI services: tutor, quiz generation (validated), document understanding, summaries and flashcards.
Every LLM call is logged in AIUsage. When no LLM is reachable the caller gets a clearly labelled offline result; nothing is faked."""
import logging
import re
import time
from collections import Counter

from django.conf import settings

from apps.learning.models import Flashcard, Question, Topic, TopicMastery

from . import rag
from .models import AIMessage, AIUsage
from .nlp import sentences, tokens
from .providers import LLMError, extract_json, get_provider

log = logging.getLogger(__name__)
OFFLINE = "offline"

MODES = {
    "beginner": "Explain for a complete beginner: plain words, short sentences, an everyday analogy, no jargon without defining it.",
    "intermediate": "Explain at an intermediate level: assume basic familiarity, include the key formula or rule and one worked example.",
    "advanced": "Explain at an advanced level: be rigorous and concise, include edge cases, derivations or deeper connections.",
    "step": "Explain strictly step by step: numbered steps, each one small, and state the result of each step.",
    "examples": "Teach mainly through 2-3 concrete practical examples from real life, then state the general rule.",
    "exam": "Exam preparation: give the key points to memorise, common exam traps, and end with one exam-style question (do not reveal its answer yet).",
}


def call_llm(user, feature, messages, json_mode=False, max_tokens=800):
    """Returns (text, engine_label) or raises LLMError. Logs usage, latency and errors."""
    prov = get_provider()
    if prov is None:
        raise LLMError("no LLM configured")
    t0 = time.time()
    try:
        out = prov.chat(messages, json_mode=json_mode, max_tokens=max_tokens)
    except LLMError as e:
        AIUsage.objects.create(user=user, feature=feature, engine=prov.label, ok=False, error=str(e)[:200], latency_ms=int((time.time() - t0) * 1000))
        raise
    pt, ct = prov.usage
    cost = (pt * settings.AI_COST_PER_1K["prompt"] + ct * settings.AI_COST_PER_1K["completion"]) / 1000
    AIUsage.objects.create(user=user, feature=feature, engine=prov.label, prompt_tokens=pt, completion_tokens=ct, cost_usd=cost,
                           latency_ms=int((time.time() - t0) * 1000))
    return out, prov.label


def student_context(user, lang):
    ms = TopicMastery.objects.filter(student=user, attempts__gt=0).select_related("topic").order_by("score")
    if not ms:
        return "No assessment data yet."
    parts = [f"{m.topic.name_en}: {round(m.score*100)}% mastery" for m in ms[:8]]
    return "Student's topic mastery (lowest first): " + "; ".join(parts)


def tutor_reply(user, conv, text, intent="explain"):
    """intent: explain | hint | answer | followups. Returns the saved assistant AIMessage."""
    lang = conv.language
    sources = rag.retrieve(user, text, lang, k=4)
    hist = list(conv.messages.order_by("-id")[:8])[::-1]
    sys = ("You are Smart Study AI, a patient personal tutor. " + MODES.get(conv.mode, MODES["intermediate"]) +
           f" Reply in {'Arabic' if lang == 'ar' else 'English'}. " + student_context(user, lang) + " Adapt difficulty to this student. "
           "Do not just give final answers to exercises: give a hint first unless the student explicitly asks for the full answer. "
           "End with 1-2 short follow-up questions that test understanding. ")
    if sources:
        sys += ("Use ONLY the numbered sources below when they are relevant and cite them like [1]. If the sources do not cover the question, "
                "say so and answer from general knowledge, clearly marked as such.\n" +
                "\n".join(f"[{i+1}] ({s['label']}) {s['text']}" for i, s in enumerate(sources)))
    if intent == "hint":
        sys += " The student asked for a HINT only: give one hint, do not reveal the answer."
    elif intent == "answer":
        sys += " The student asked for the full worked answer: give it with the reasoning."
    msgs = [{"role": "system", "content": sys}] + [{"role": m.role, "content": m.content} for m in hist] + [{"role": "user", "content": text}]
    try:
        out, engine = call_llm(user, "tutor", msgs, max_tokens=900)
        srcs = [{"n": i + 1, "label": s["label"], "kind": s["kind"], "id": s["id"]} for i, s in enumerate(sources)]
    except LLMError as e:
        engine = OFFLINE
        if sources:
            out = ("⚠ Offline mode: no AI model could be reached, so I can't explain in my own words. Here are the most relevant passages from your "
                   "materials:\n\n" + "\n\n".join(f"[{i+1}] {s['text']}" for i, s in enumerate(sources)))
        else:
            out = ("⚠ Offline mode: no AI model could be reached and nothing in your lessons or uploaded materials matches this question. "
                   "Try again in a minute, or open a lesson from the Learn page.")
        srcs = [{"n": i + 1, "label": s["label"], "kind": s["kind"], "id": s["id"]} for i, s in enumerate(sources)]
    return AIMessage.objects.create(conversation=conv, role="assistant", content=out, sources=srcs, engine=engine)


# --- Quiz generation with validation ---------------------------------------
def validate_ai_question(d, kind):
    """Returns a clean dict or None. Rejects malformed, ambiguous or self-inconsistent items."""
    try:
        text = str(d["question"]).strip()
        expl = str(d.get("explanation", "")).strip()
        diff = min(max(int(d.get("difficulty", 2)), 1), 3)
        if len(text) < 10 or len(text) > 600:
            return None
        if kind in ("mcq", "tf"):
            opts = [str(o).strip() for o in d["options"]]
            if kind == "tf":
                opts = ["True", "False"]
            if len(opts) != (2 if kind == "tf" else 4) or len(set(o.lower() for o in opts)) != len(opts) or any(not o for o in opts):
                return None
            idx = int(d["answer_index"])
            if not 0 <= idx < len(opts):
                return None
            return {"kind": kind, "text": text, "options": opts, "answer": str(idx), "accepted": [], "explanation": expl, "difficulty": diff}
        ans = str(d["answer"]).strip()
        if not ans or len(ans) > 120:
            return None
        acc = list({a.strip().lower() for a in ([ans] + [str(x) for x in d.get("accepted", [])]) if a and a.strip()})
        return {"kind": kind, "text": text, "options": [], "answer": ans, "accepted": acc, "explanation": expl, "difficulty": diff}
    except Exception:
        return None


def generate_questions(user, topic, n=5, kinds=("mcq",), difficulty=None, lang="en", material=None):
    """Returns (questions, engine, notes). LLM first (validated, deduplicated); falls back to the curated question bank."""
    notes = []
    engine = OFFLINE
    got = []
    fresh = 0
    ctx = material or "\n".join(l.body_en[:800] for l in topic.lessons.all()[:2])
    kind_txt = ", ".join(kinds)
    prompt = (f"Write {n} exam-quality questions for the topic \"{topic.name_en}\" (subject {topic.subject.name_en}). Allowed question types: {kind_txt}. "
              f"Difficulty: {difficulty or 'mixed 1-3'}. Language of text: {'Arabic' if lang == 'ar' else 'English'}. "
              "Return ONLY JSON: {\"questions\":[{\"type\":\"mcq|tf|short|problem\",\"question\":str,\"options\":[4 strings for mcq],\"answer_index\":int (mcq/tf: 0=True),"
              "\"answer\":str (short/problem),\"accepted\":[alt strings],\"difficulty\":1-3,\"explanation\":str}]}. "
              "Exactly one option must be correct. Base facts on this material if provided:\n" + (ctx or "(none)"))
    try:
        out, engine = call_llm(user, "quiz", [{"role": "system", "content": "You write accurate, unambiguous educational questions and output strict JSON."},
                                              {"role": "user", "content": prompt}], json_mode=True, max_tokens=1800)
        raw = extract_json(out)
        raw = raw.get("questions", []) if isinstance(raw, dict) else raw
        seen = set()
        for d in raw:
            kind = str(d.get("type", "mcq")).lower()
            if kind not in kinds:
                continue
            v = validate_ai_question(d, kind)
            if not v or v["text"].lower() in seen:
                continue
            seen.add(v["text"].lower())
            q = Question(subject=topic.subject, topic=topic, kind=kind, difficulty=v["difficulty"], options=v["options"], answer=v["answer"],
                         accepted=v["accepted"], source="ai", owner=user)
            if lang == "ar":
                q.text_ar, q.explanation_ar = v["text"], v["explanation"]
                q.text_en = v["text"]
                q.explanation_en = v["explanation"]
            else:
                q.text_en, q.explanation_en = v["text"], v["explanation"]
            q.save()
            got.append(q)
            fresh += 1
        if len(got) < len(raw):
            notes.append(f"{len(raw)-len(got)} AI question(s) were rejected by validation")
    except (LLMError, ValueError, KeyError) as e:
        notes.append(f"AI generation unavailable ({str(e)[:80]}); used the curated question bank")
        engine = OFFLINE
    if len(got) < n:
        from apps.learning.engine import pick_questions
        have = {q.id for q in got}
        bank = [q for q in pick_questions(user, [topic], n * 2) if q.id not in have and q.kind in kinds]
        if bank and got:
            notes.append("topped up from the curated question bank")
        got += bank[: n - len(got)]
        if not fresh and got:
            engine = "question-bank"
    return got[:n], engine, notes


# --- Documents: summary + flashcards -----------------------------------------
def extractive_summary(text, k=5):
    sents = sentences(text)
    if not sents:
        return ""
    freq = Counter(t for s in sents for t in tokens(s))
    scored = [(sum(freq[t] for t in tokens(s)) / (len(tokens(s)) ** 0.6 + 1), i, s) for i, s in enumerate(sents)]
    top = sorted(sorted(scored, reverse=True)[:k], key=lambda x: x[1])
    return "\n".join("• " + s for _, _, s in top)


def summarize_document(user, doc, lang="en"):
    body = (doc.text or "")[:9000]
    try:
        out, engine = call_llm(user, "summary", [
            {"role": "system", "content": f"Summarise study material into clear bullet points for a student. Reply in {'Arabic' if lang == 'ar' else 'English'}."},
            {"role": "user", "content": body}], max_tokens=700)
        doc.summary, doc.summary_engine = out, engine
    except LLMError:
        doc.summary, doc.summary_engine = extractive_summary(doc.text), OFFLINE
    doc.save(update_fields=["summary", "summary_engine"])
    return doc


def offline_flashcards(text, n=8):
    cards = []
    for s in sentences(text):
        m = re.match(r"^(.{3,60}?)\s+(?:is|are|means|refers to|يعني|هو|هي)\s+(.{15,300})$", s)
        if m:
            cards.append((f"What is {m.group(1).strip()}?" if re.match(r"^[A-Za-z]", s) else m.group(1).strip() + "؟", m.group(2).strip().rstrip(".")))
        if len(cards) >= n:
            break
    return cards


def make_flashcards(user, doc, n=8, lang="en"):
    cards, engine = [], OFFLINE
    try:
        out, engine = call_llm(user, "flashcards", [
            {"role": "system", "content": "Create study flashcards. Return ONLY JSON {\"cards\":[{\"front\":str,\"back\":str}]}. Facts must come from the text."},
            {"role": "user", "content": f"Make {n} flashcards in {'Arabic' if lang == 'ar' else 'English'} from:\n{(doc.text or '')[:7000]}"}], json_mode=True, max_tokens=1200)
        raw = extract_json(out)
        raw = raw.get("cards", []) if isinstance(raw, dict) else raw
        cards = [(str(c["front"]).strip()[:400], str(c["back"]).strip()) for c in raw if c.get("front") and c.get("back")]
    except (LLMError, ValueError, KeyError, TypeError):
        cards = offline_flashcards(doc.text, n)
        engine = OFFLINE
    objs = [Flashcard(student=user, document=doc, front=f, back=b, source="ai" if engine != OFFLINE else "doc") for f, b in cards[:n]]
    Flashcard.objects.bulk_create(objs)
    return objs, engine


def ask_document(user, doc, question, lang="en"):
    srcs = rag.retrieve(user, question, lang, k=3, document_id=doc.id)
    if not srcs:
        return {"answer": "I could not find anything about that in this document.", "engine": OFFLINE, "sources": []}
    ctx = "\n".join(f"[{i+1}] {s['text']}" for i, s in enumerate(srcs))
    try:
        out, engine = call_llm(user, "doc_qa", [
            {"role": "system", "content": f"Answer ONLY from the numbered excerpts, cite like [1]. If not answered, say so. Reply in {'Arabic' if lang == 'ar' else 'English'}."},
            {"role": "user", "content": f"Excerpts:\n{ctx}\n\nQuestion: {question}"}], max_tokens=600)
    except LLMError:
        out, engine = "⚠ Offline mode: showing the best matching passages instead of an AI answer:\n\n" + ctx, OFFLINE
    return {"answer": out, "engine": engine, "sources": [{"n": i + 1, "label": s["label"]} for i, s in enumerate(srcs)]}
