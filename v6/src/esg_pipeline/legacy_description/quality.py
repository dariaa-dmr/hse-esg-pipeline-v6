"""Exact reusable lexical checks from v5.5; no factual inference."""
import re

FORBIDDEN_WORDS = ["лидер", "лучший", "уникальный", "динамично развивающийся", "неизвестн", "нет данных"]

def split_sentences(text: str) -> list[str]:
    text = re.sub(r"\s+", " ", str(text or "")).strip()
    if not text:
        return []
    protected = text

    # Protect common Russian numeric and financial abbreviations.
    protected = re.sub(r"\bруб\.", "руб<dot>", protected, flags=re.I)
    protected = re.sub(r"\bтыс\.", "тыс<dot>", protected, flags=re.I)
    protected = re.sub(r"\bмлн\.", "млн<dot>", protected, flags=re.I)
    protected = re.sub(r"\bмлрд\.", "млрд<dot>", protected, flags=re.I)

    # Protect address/territory abbreviations such as ВН.ТЕР.Г.
    protected = re.sub(r"\bВН\.", "ВН<dot>", protected, flags=re.I)
    protected = re.sub(r"\bТЕР\.", "ТЕР<dot>", protected, flags=re.I)
    protected = re.sub(r"(?<![А-Яа-яA-Za-z])[Гг]\.", "г<dot>", protected)

    parts = [
        part.replace("<dot>", ".").strip()
        for part in re.split(r"(?<=[.!?])\s+", protected)
        if part.strip()
    ]
    return parts
