"""Content checksums for every node of the generated textbook JSON.
 
The same code is used by main.py (when data is generated) and by
load_to_postgres.py (when a checksum is missing), so both always agree.
 
A checksum is the MD5 of the node's own content fields in canonical JSON.
It never covers `id`, `checksum` or child nodes, so editing one question does
not change the checksum of its paragraph, section or lesson.
"""
import hashlib
import json
from typing import Any
 
# Fields that make up the content of each kind of node.
CHECKSUM_FIELDS: dict[str, tuple[str, ...]] = {
    "topic": ("topic", "name"),
    "lesson": ("name",),
    "section": ("name",),
    "paragraph": ("content",),
    "quiz": ("question", "options", "answer"),
    "fill_in_the_blank": ("question", "answer"),
    "match_pair": ("column_a", "column_b"),
    "true_false": ("statement", "answer"),
    # The vector is included so the stored row is refreshed if the embedding
    # model (and therefore the vector) changes.
    "short_answer": ("question", "answer", "vector"),
    "long_answer": ("question", "answer", "vector"),
}
 
# paragraph["exercises"] key -> node kind
EXERCISE_KINDS: dict[str, str] = {
    "quizzes": "quiz",
    "fill_in_the_blanks": "fill_in_the_blank",
    "match_the_columns": "match_pair",
    "true_false": "true_false",
    "short_answers": "short_answer",
    "long_answers": "long_answer",
}
 
 
def compute_checksum(kind: str, item: dict[str, Any]) -> str:
    payload = {field: item.get(field) for field in CHECKSUM_FIELDS[kind]}
    canonical = json.dumps(
        payload, sort_keys=True, ensure_ascii=False, separators=(",", ":")
    )
    return hashlib.md5(canonical.encode("utf-8"), usedforsecurity=False).hexdigest()
 
 
def _stamp(kind: str, item: dict[str, Any], recompute: bool) -> None:
    if recompute or not item.get("checksum"):
        item["checksum"] = compute_checksum(kind, item)
 
 
def add_checksums(book: dict[str, Any], recompute: bool = False) -> dict[str, Any]:
    """Add a `checksum` to the topic and every lesson, section, paragraph and exercise.
 
    Existing checksums are kept unless `recompute` is True. The dict is changed in
    place and also returned.
    """
    _stamp("topic", book, recompute)
    for lesson in book.get("lessons") or []:
        _stamp("lesson", lesson, recompute)
        for section in lesson.get("sections") or []:
            _stamp("section", section, recompute)
            for paragraph in section.get("paragraphs") or []:
                _stamp("paragraph", paragraph, recompute)
                exercises = paragraph.get("exercises") or {}
                for key, kind in EXERCISE_KINDS.items():
                    for item in exercises.get(key) or []:
                        _stamp(kind, item, recompute)
    return book
 