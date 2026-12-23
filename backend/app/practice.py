"""练习模式：挖空听写与盲听听写的出题、判分。

出题用固定随机种子，同一份字幕 + 同一个种子 → 同一套空，
这样刷新页面重来还练的是同一套题。
"""
from __future__ import annotations

import difflib
import random
import re
from typing import Any

# 高频虚词不挖，留着才能读懂句子
STOPWORDS = {
    "a", "an", "the", "and", "or", "but", "if", "of", "at", "by", "for", "with",
    "to", "from", "in", "on", "of", "as", "is", "are", "was", "were", "be",
    "been", "being", "have", "has", "had", "do", "does", "did", "will",
    "would", "can", "could", "should", "shall", "may", "might", "must",
    "that", "this", "these", "those", "it", "its", "he", "she", "they",
    "them", "his", "her", "their", "we", "us", "our", "you", "your", "i",
    "me", "my", "not", "no", "so", "than", "then", "there", "here", "when",
    "while", "up", "down", "out", "off", "over", "under", "about", "into",
    "through", "after", "before", "between", "also", "very", "just", "more",
    "most", "such", "only", "own", "same", "too", "s", "t", "re", "ve", "ll",
    "d", "m",
}

_PUNCT_RE = re.compile(r"[^a-z0-9']+")


def normalize(word: str) -> str:
    """归一化用于判分：去标点、小写、压缩空格。"""
    return _PUNCT_RE.sub("", word.lower().strip())


def _is_blankable(word: dict[str, Any]) -> bool:
    core = word["core"]
    if len(core) < 3:
        return False
    if core.lower() in STOPWORDS:
        return False
    if not any(ch.isalpha() for ch in core):
        return False
    return True


def _slice_segments(
    segments: list[dict[str, Any]], start: float, end: float
) -> list[dict[str, Any]]:
    """取时间范围内的字幕段。"""
    out = []
    for seg in segments:
        if seg["end"] <= start or seg["start"] >= end:
            continue
        out.append(seg)
    return out


def make_cloze(
    segments: list[dict[str, Any]],
    start: float = 0.0,
    end: float = 0.0,
    ratio: float = 0.25,
    seed: int = 0,
    max_blanks: int = 40,
) -> dict[str, Any]:
    """生成挖空听写题。

    返回的 blanks 里含正确答案，只发给判分接口用；
    练习接口下发时会剔除。
    """
    subset = _slice_segments(segments, start, end)
    candidates: list[tuple[int, int]] = []
    for si, seg in enumerate(subset):
        for wi, word in enumerate(seg["words"]):
            if _is_blankable(word):
                candidates.append((si, wi))

    if not candidates:
        return {"sentences": [], "blanks": [], "total_words": 0}

    rng = random.Random(seed)
    count = max(1, min(int(len(candidates) * ratio), max_blanks, len(candidates)))
    chosen = set(rng.sample(candidates, count))

    sentences: list[dict[str, Any]] = []
    blanks: list[dict[str, Any]] = []
    blank_index = 0
    for si, seg in enumerate(subset):
        tokens: list[dict[str, Any]] = []
        for wi, word in enumerate(seg["words"]):
            if (si, wi) in chosen:
                tokens.append(
                    {
                        "type": "blank",
                        "index": blank_index,
                        "text": word["text"],
                        "start": word["start"],
                        "end": word["end"],
                    }
                )
                blanks.append(
                    {
                        "index": blank_index,
                        "answer": word["core"],
                        "start": word["start"],
                        "end": word["end"],
                        "segment_id": seg["id"],
                    }
                )
                blank_index += 1
            else:
                tokens.append(
                    {
                        "type": "text",
                        "text": word["text"],
                        "start": word["start"],
                        "end": word["end"],
                    }
                )
        sentences.append(
            {
                "id": seg["id"],
                "start": seg["start"],
                "end": seg["end"],
                "text": seg["text"],
                "tokens": tokens,
            }
        )

    return {
        "sentences": sentences,
        "blanks": blanks,
        "total_words": sum(len(s["words"]) for s in subset),
    }


def grade_cloze(
    blanks: list[dict[str, Any]], answers: dict[str, str]
) -> dict[str, Any]:
    """判分。answers 是 {blank_index: 用户填写}。"""
    results = []
    correct = 0
    for blank in blanks:
        raw = (answers.get(str(blank["index"])) or answers.get(blank["index"]) or "").strip()
        expected = normalize(blank["answer"])
        given = normalize(raw)
        if not given:
            status = "missing"
        elif given == expected:
            status = "correct"
        else:
            status = "wrong"
        if status == "correct":
            correct += 1
        results.append(
            {
                "index": blank["index"],
                "answer": blank["answer"],
                "user": raw,
                "status": status,
            }
        )
    total = len(blanks)
    return {
        "results": results,
        "correct": correct,
        "total": total,
        "score": round(correct / total, 4) if total else 0.0,
    }


def reference_text(segments: list[dict[str, Any]], start: float, end: float) -> str:
    subset = _slice_segments(segments, start, end)
    return " ".join(s["text"] for s in subset)


def grade_blind(
    segments: list[dict[str, Any]],
    start: float,
    end: float,
    user_text: str,
) -> dict[str, Any]:
    """盲听听写判分：按词做对齐 diff，标出对/漏/错/多。"""
    ref_words = reference_text(segments, start, end).split()
    user_words = user_text.split()

    ref_norm = [normalize(w) for w in ref_words]
    user_norm = [normalize(w) for w in user_words]

    matcher = difflib.SequenceMatcher(a=ref_norm, b=user_norm, autojunk=False)
    ops: list[dict[str, Any]] = []
    matched = 0

    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            matched += i2 - i1
            for k in range(i1, i2):
                ops.append({"op": "equal", "ref": ref_words[k], "user": user_words[j1 + k - i1]})
        elif tag == "replace":
            span = max(i2 - i1, j2 - j1)
            for k in range(span):
                ref_w = ref_words[i1 + k] if i1 + k < i2 else None
                user_w = user_words[j1 + k] if j1 + k < j2 else None
                if ref_w and user_w:
                    ops.append({"op": "wrong", "ref": ref_w, "user": user_w})
                elif ref_w:
                    ops.append({"op": "missing", "ref": ref_w, "user": None})
                else:
                    ops.append({"op": "extra", "ref": None, "user": user_w})
        elif tag == "delete":
            for k in range(i1, i2):
                ops.append({"op": "missing", "ref": ref_words[k], "user": None})
        elif tag == "insert":
            for k in range(j1, j2):
                ops.append({"op": "extra", "ref": None, "user": user_words[k]})

    total_ref = len(ref_words)
    accuracy = round(matched / total_ref, 4) if total_ref else 0.0
    return {
        "ops": ops,
        "matched": matched,
        "total_ref": total_ref,
        "total_user": len(user_words),
        "accuracy": accuracy,
    }
