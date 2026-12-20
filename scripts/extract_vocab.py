"""Zero-token sentence scoring + minimal-token Gemini formatting."""

from __future__ import annotations

import json
import os
import re
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from typing import Optional

from .wordlists import (
    BASIC_WORDS,
    NEWS_PHRASES,
    NEWS_WORDS,
    NOISE_SENTENCE_PATTERNS,
    TOEFL_WORDS,
)

DEFAULT_GEMINI_MODEL = "gemini-2.5-flash-lite"


@dataclass
class VocabItem:
    id: str
    date: str
    show_id: str
    show_name: str
    term: str
    meaning_ja: str
    example: str
    tag: str = "word"  # "phrase" | "word"
    note_ja: str = ""
    source_sentence: str = ""
    score: int = 0
    seen_count: int = 0
    mastered: bool = False

    def to_dict(self) -> dict:
        return asdict(self)


def split_sentences(text: str) -> list[str]:
    """Split raw transcript text into reasonably sized clean sentences."""
    if not text:
        return []
    text = re.sub(r"\s+", " ", text).strip()
    # Simple sentence boundary splitter avoiding common abbreviations
    parts = re.split(r"(?<=[.!?])\s+(?=[A-Z\"'])", text)
    sentences: list[str] = []
    for p in parts:
        s = p.strip()
        words = s.split()
        if not (6 <= len(words) <= 38):
            continue
        low = s.lower()
        if any(noise in low for noise in NOISE_SENTENCE_PATTERNS):
            continue
        sentences.append(s)
    return sentences


def _extract_candidates(
    text: str,
    existing_terms: set[str],
    limit: int = 8,
) -> list[dict]:
    """Pick top candidate terms + exact original sentences using ZERO LLM tokens."""
    sentences = split_sentences(text)
    if not sentences and text.strip():
        sentences = [text.strip()[:260]]

    candidates: dict[str, dict] = {}

    for sent in sentences:
        low_sent = sent.lower()

        # 1. Multi-word news phrases (highest signal)
        for phrase in NEWS_PHRASES:
            if phrase in low_sent and phrase not in existing_terms:
                if phrase not in candidates or len(sent) < len(candidates[phrase]["sentence"]):
                    candidates[phrase] = {
                        "term": phrase,
                        "sentence": sent,
                        "tag": "phrase",
                        "score": 120,
                    }

        # 2. Single content words
        tokens = re.findall(r"[A-Za-z][A-Za-z'-]{4,}", sent)
        for raw_tok in tokens:
            tok = raw_tok.lower().strip("'-")
            if len(tok) < 5 or tok in BASIC_WORDS or tok in existing_terms:
                continue
            # Skip likely proper nouns mid-sentence unless known news/TOEFL term
            in_toefl = tok in TOEFL_WORDS
            in_news = tok in NEWS_WORDS
            if not (in_toefl or in_news):
                if raw_tok[0].isupper() and not sent.startswith(raw_tok):
                    continue
                if len(tok) < 7:
                    continue

            if in_toefl and in_news:
                score = 100
                tag = "word"
            elif in_toefl:
                score = 85
                tag = "word"
            elif in_news:
                score = 85
                tag = "word"
            else:
                score = 40 + min(len(tok), 14)
                tag = "word"

            # Prefer clearer, shorter context sentences
            if 10 <= len(sent.split()) <= 24:
                score += 10

            prev = candidates.get(tok)
            if not prev or score > prev["score"]:
                candidates[tok] = {
                    "term": tok,
                    "sentence": sent,
                    "tag": tag,
                    "score": score,
                }

    ranked = sorted(candidates.values(), key=lambda c: (-c["score"], len(c["sentence"])))

    # Avoid picking multiple terms from the exact same sentence when possible
    selected: list[dict] = []
    used_sentences: set[str] = set()
    for cand in ranked:
        if cand["sentence"] in used_sentences and len(ranked) > limit * 2:
            continue
        selected.append(cand)
        used_sentences.add(cand["sentence"])
        if len(selected) >= limit:
            break

    return selected


def _call_gemini_minimal(
    candidates: list[dict],
    api_key: str,
    model: str = DEFAULT_GEMINI_MODEL,
) -> Optional[list[dict]]:
    """Use the lightest Gemini model on ONLY the pre-filtered 8-10 terms+sentences."""
    if not candidates:
        return []

    compact_input = [
        {"term": c["term"], "sentence": c["sentence"], "tag": c["tag"]}
        for c in candidates
    ]
    prompt = (
        "You are creating ultra-concise English listening flashcards for a Japanese listener "
        "enjoying US news podcasts.\n"
        "For each input item, return a JSON array with the EXACT same order and fields:\n"
        '- "term": normalized key word/expression (keep concise)\n'
        '- "meaning_ja": concise natural Japanese meaning in this news context (max 15 Japanese chars if possible)\n'
        '- "example": short, natural spoken-style English sentence using the term (10-16 words, faithful to news context)\n'
        '- "tag": "phrase" | "word"\n'
        '- "note_ja": optional super short nuance/listening tip (empty string if unnecessary)\n'
        "Return ONLY valid JSON array, no markdown fences.\n"
        f"INPUT: {json.dumps(compact_input, ensure_ascii=False)}"
    )

    url = (
        f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        f"?key={api_key}"
    )
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {
            "temperature": 0.2,
            "responseMimeType": "application/json",
        },
    }

    try:
        import requests

        resp = requests.post(url, json=payload, timeout=30)
        resp.raise_for_status()
        data = resp.json()
        text = data["candidates"][0]["content"]["parts"][0]["text"].strip()
        # Strip accidental markdown fences
        text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.IGNORECASE).strip()
        parsed = json.loads(text)
        if isinstance(parsed, list) and len(parsed) > 0:
            return parsed
    except Exception as exc:
        print(f"[warn] Gemini call failed ({model}), falling back to 0-token output: {exc}")
    return None


def _make_item_id(show_id: str, date_str: str, term: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", term.lower()).strip("-")[:32]
    return f"{show_id}-{date_str}-{slug}"


def extract_vocab_items(
    text: str,
    show_id: str,
    show_name: str,
    date_str: Optional[str] = None,
    existing_terms: Optional[set[str]] = None,
    limit: int = 8,
    use_gemini: bool = True,
) -> tuple[list[VocabItem], str]:
    """
    Extract vocab items from transcript text.
    Returns (items, mode) where mode is "gemini:<model>" or "zero_token_fallback".
    """
    if not date_str:
        date_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    seen = {t.lower().strip() for t in (existing_terms or set())}

    candidates = _extract_candidates(text, seen, limit=limit)
    if not candidates:
        return [], "empty"

    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    model = os.environ.get("GEMINI_MODEL", DEFAULT_GEMINI_MODEL).strip() or DEFAULT_GEMINI_MODEL

    enriched = None
    mode = "zero_token_fallback"
    if use_gemini and api_key:
        enriched = _call_gemini_minimal(candidates, api_key=api_key, model=model)
        if enriched:
            mode = f"gemini:{model}"

    items: list[VocabItem] = []
    for idx, cand in enumerate(candidates):
        term = cand["term"]
        meaning_ja = "（要確認：APIキー未設定）"
        example = cand["sentence"]
        tag = cand["tag"]
        note_ja = ""

        if enriched and idx < len(enriched) and isinstance(enriched[idx], dict):
            e = enriched[idx]
            term = str(e.get("term") or term).strip()
            meaning_ja = str(e.get("meaning_ja") or meaning_ja).strip()
            example = str(e.get("example") or example).strip()
            raw_tag = str(e.get("tag") or tag).strip().lower()
            if raw_tag in ("phrase", "word"):
                tag = raw_tag
            note_ja = str(e.get("note_ja") or "").strip()

        items.append(
            VocabItem(
                id=_make_item_id(show_id, date_str, term),
                date=date_str,
                show_id=show_id,
                show_name=show_name,
                term=term,
                meaning_ja=meaning_ja,
                example=example,
                tag=tag,
                note_ja=note_ja,
                source_sentence=cand["sentence"],
                score=cand["score"],
            )
        )

    return items, mode
