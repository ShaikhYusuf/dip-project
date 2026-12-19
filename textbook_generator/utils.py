import json
import os
import tempfile
from pathlib import Path
from typing import Any

from schemas import TopicNode


def merge_book(topic: str, topic_name: str, lessons: list[dict[str, Any]]) -> dict[str, Any]:
    """Validate and return the completed hierarchical book."""
    book = TopicNode(topic=topic, name=topic_name, lessons=lessons)
    return book.model_dump()


def save_book(book: dict[str, Any], output_path: str = "book.json") -> None:
    """Atomically overwrite the JSON file with the latest book/progress snapshot."""
    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)

    # Write to a temporary file in the destination directory, then replace the
    # target. This prevents a failed write from leaving a truncated JSON file.
    temp_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as temp_file:
            temp_path = Path(temp_file.name)
            json.dump(book, temp_file, ensure_ascii=False, indent=2)
            temp_file.write("\n")
            temp_file.flush()
            os.fsync(temp_file.fileno())

        os.replace(temp_path, path)
    finally:
        if temp_path is not None and temp_path.exists():
            temp_path.unlink()
