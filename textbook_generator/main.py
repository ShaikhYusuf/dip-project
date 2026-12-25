import argparse
import difflib
import json
import os
import re
from typing import Any, Callable, Iterator, TypedDict
 
from langchain_core.output_parsers import JsonOutputParser
from langchain_core.prompts import PromptTemplate
from langchain_core.runnables import RunnableLambda
from langchain_ollama import ChatOllama, OllamaEmbeddings
from langgraph.graph import END, StateGraph
from pydantic import BaseModel
 
from prompts import (
    LESSON_PROMPT,
    SECTION_PROMPT,
    PARAGRAPH_PROMPT,
    QUIZ_PROMPT,
    FILL_BLANK_PROMPT,
    MATCH_COLUMNS_PROMPT,
    TRUE_FALSE_PROMPT,
    SHORT_ANSWER_PROMPT,
    LONG_ANSWER_PROMPT,
)
from schemas import (
    LessonListOutput,
    SectionListOutput,
    ParagraphListOutput,
    QuizListOutput,
    FillBlankListOutput,
    MatchColumnsListOutput,
    TrueFalseListOutput,
    ShortAnswerListOutput,
    LongAnswerListOutput,
)
from checksums import add_checksums
from utils import merge_book, save_book
 
try:  # optional: pip install json-repair
    from json_repair import repair_json
except ImportError:
    repair_json = None
 
NUM_OF_LESSON = 1
NUM_OF_SECTION = 3
NUM_OF_PARAGRAPH = 2
NUM_OF_QUIZZES = 3
 
NUM_OF_FILL_BLANKS = 3
NUM_OF_MATCH_PAIRS = 4
NUM_OF_TRUE_FALSE = 3
NUM_OF_SHORT_ANSWERS = 2
NUM_OF_LONG_ANSWERS = 1
 
MODEL_NAME = "ministral-3:3b"
MAX_RETRIES = 3  # attempts per paragraph before giving up
# Ask Ollama to constrain generation to each step's JSON schema, which prevents
# missing commas/keys. Set to False if your Ollama version rejects it.
USE_STRUCTURED_OUTPUT = True
 
# Open-source embedding model served by Ollama (run: ollama pull nomic-embed-text).
# Alternatives: "bge-m3" (multilingual), "mxbai-embed-large", "embeddinggemma".
EMBEDDING_MODEL = "nomic-embed-text"
VECTOR_PRECISION = 6  # decimals kept per vector component (keeps the JSON smaller)
 
PARAGRAPH_INPUTS = [
    "topic", "lesson_name", "section_id", "section_name",
    "paragraph_id", "paragraph_content",
]
 
 
class BookState(TypedDict, total=False):
    topic: str
    topic_code: str
    topic_name: str
    output_path: str
    outline: list[dict[str, Any]]
    lessons: list[dict[str, Any]]
    book: dict[str, Any]
 
 
llm = ChatOllama(model=MODEL_NAME, temperature=0.3)
embeddings = OllamaEmbeddings(model=EMBEDDING_MODEL)
 
 
# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------
 
def save_progress(state: BookState) -> None:
    progress = {
        "topic": state["topic"],
        "name": state.get("topic_name", state["topic"]),
        "lessons": state.get("lessons", []),
    }
    # Refresh every checksum before writing, so each item has one as soon as it
    # exists and it is updated whenever the item changes (e.g. a vector backfill).
    add_checksums(progress, recompute=True)
    save_book(progress, state["output_path"])
 
 
def parse_json_output(message) -> Any:
    """Turn the model reply into JSON, tolerating code fences and small syntax slips."""
    text = getattr(message, "content", message)
    text = text.strip() if isinstance(text, str) else str(text)
 
    fenced = re.match(r"^```(?:json)?\s*(.*?)\s*```$", text, re.S)
    if fenced:
        text = fenced.group(1)
    if not text:
        raise ValueError("Model returned an empty response.")
 
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        if repair_json is not None:
            repaired = repair_json(text, return_objects=True)
            if isinstance(repaired, (dict, list)) and repaired:
                return repaired
        raise ValueError(f"Invalid JSON from model ({exc}): {text[:300]}") from exc
 
 
def make_chain(template: str, schema, input_variables: list[str], **partials: str):
    """Build prompt | llm | JSON parser for a prompt template and output schema."""
    parser = JsonOutputParser(pydantic_object=schema)  # used for format instructions only
    prompt = PromptTemplate(
        template=template,
        input_variables=input_variables,
        partial_variables={
            **partials,
            "format_instructions": parser.get_format_instructions(),
        },
    )
    model = (
        ChatOllama(model=MODEL_NAME, temperature=0.3, format=schema.model_json_schema())
        if USE_STRUCTURED_OUTPUT
        else llm
    )
    return prompt | model | RunnableLambda(parse_json_output)
 
 
def iter_paragraphs(state: BookState) -> Iterator[tuple[dict, dict, dict]]:
    for lesson in state["lessons"]:
        for section in lesson["sections"]:
            for paragraph in section["paragraphs"]:
                yield lesson, section, paragraph
 
 
def paragraph_inputs(lesson: dict, section: dict, paragraph: dict, state: BookState) -> dict:
    return {
        "topic": state["topic"],
        "lesson_name": lesson["name"],
        "section_id": section["id"],
        "section_name": section["name"],
        "paragraph_id": paragraph["id"],
        "paragraph_content": paragraph["content"],
    }
 
 
def load_progress(path: str, topic: str) -> list[dict[str, Any]]:
    """Load lessons from an existing output file so generation can resume."""
    if not os.path.exists(path):
        return []
 
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        lessons = data["lessons"]
        if not isinstance(lessons, list):
            raise TypeError("'lessons' is not a list")
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise SystemExit(
            f"Cannot resume from {path}: {exc}. Fix the file or run with --fresh."
        )
 
    if data.get("topic") not in (None, topic):
        raise SystemExit(
            f'{path} was generated for topic "{data.get("topic")}", not "{topic}". '
            f"Use a different --output or run with --fresh."
        )
 
    # Migrate older files where quizzes sat directly on the paragraph.
    for _, _, paragraph in iter_paragraphs({"lessons": lessons}):  # type: ignore[arg-type]
        legacy_quizzes = paragraph.pop("quizzes", None)
        exercises = ensure_exercises(paragraph)
        if legacy_quizzes and not exercises.get("quizzes"):
            exercises["quizzes"] = legacy_quizzes
        exercises.setdefault("quizzes", [])
 
        # Migrate quizzes whose answer is option text to a zero-based index.
        quizzes = exercises["quizzes"]
        if any(isinstance(q.get("answer"), str) for q in quizzes):
            try:
                for q in quizzes:
                    lowered = [str(o).strip().casefold() for o in q["options"]]
                    q["answer"] = lowered.index(str(q["answer"]).strip().casefold())
            except (KeyError, ValueError):
                exercises["quizzes"] = []  # cannot convert: regenerate these quizzes
 
        # Match-the-columns no longer stores an answer.
        for pair in exercises.get("match_the_columns", []):
            pair.pop("answer", None)
 
    add_checksums({"lessons": lessons}, recompute=True)
    return lessons
 
 
def load_outline(path: str) -> dict[str, Any]:
    """Load and validate fixed chapter and subtopic names for a book."""
    try:
        with open(path, encoding="utf-8") as file:
            outline = json.load(file)
    except (OSError, ValueError) as exc:
        raise SystemExit(f"Cannot load outline from {path}: {exc}") from exc

    if not isinstance(outline, dict):
        raise SystemExit(f"Outline {path} must contain a JSON object.")

    chapters = outline.get("chapters")
    if not isinstance(chapters, list) or not chapters:
        raise SystemExit(f"Outline {path} must contain a non-empty chapters array.")

    for chapter_index, chapter in enumerate(chapters, start=1):
        if not isinstance(chapter, dict) or not isinstance(chapter.get("name"), str):
            raise SystemExit(f"Outline chapter {chapter_index} needs a name.")
        chapter["name"] = chapter["name"].strip()
        subtopics = chapter.get("subtopics")
        if not chapter["name"] or not isinstance(subtopics, list) or not subtopics:
            raise SystemExit(
                f"Outline chapter {chapter_index} needs a name and subtopics."
            )
        if any(not isinstance(subtopic, str) or not subtopic.strip() for subtopic in subtopics):
            raise SystemExit(
                f"Every subtopic in outline chapter {chapter_index} needs a name."
            )
        normalized_subtopics = [subtopic.strip() for subtopic in subtopics]
        if len({name.casefold() for name in normalized_subtopics}) != len(subtopics):
            raise SystemExit(
                f"Outline chapter {chapter_index} contains duplicate subtopics."
            )
        chapter["subtopics"] = normalized_subtopics

    if len({chapter["name"].casefold() for chapter in chapters}) != len(chapters):
        raise SystemExit(f"Outline {path} contains duplicate chapter names.")

    return outline


def validate_lessons_match_outline(
    lessons: list[dict[str, Any]], outline: list[dict[str, Any]]
) -> None:
    if len(lessons) != len(outline):
        raise SystemExit(
            "Existing output does not match the supplied outline. "
            "Use --fresh or choose a new --output path."
        )

    for lesson, chapter in zip(lessons, outline):
        section_names = [section.get("name") for section in lesson.get("sections", [])]
        if (
            lesson.get("name") != chapter["name"]
            or section_names != chapter["subtopics"]
        ):
            raise SystemExit(
                "Existing output does not match the supplied outline. "
                "Use --fresh or choose a new --output path."
            )


def exercise_items(paragraph: dict, key: str) -> list:
    return paragraph.get("exercises", {}).get(key) or []
 
 
def resolve_answer_index(options: list[str], answer: str) -> int | None:
    """Map the model's quiz answer to a zero-based option index.
 
    Accepts a letter ("B", "b.", "(B)"), a labelled option ("B. text"), the exact
    option text, or text that is a truncated / lightly reworded copy of one option.
    Returns None when the answer cannot be matched to a single option.
    """
    text = str(answer).strip().casefold()
    lowered = [o.strip().casefold() for o in options]
    if not text:
        return None
 
    if text in lowered:
        return lowered.index(text)
 
    letter = re.fullmatch(r"\(?([a-d])[\).:]?", text)
    if letter:
        return ord(letter.group(1)) - ord("a")
 
    labelled = re.match(r"\(?([a-d])[\).:]\s+(.+)", text, re.S)
    if labelled:
        rest = labelled.group(2).strip()
        return lowered.index(rest) if rest in lowered else ord(labelled.group(1)) - ord("a")
 
    if len(text) >= 15:
        prefixed = [i for i, o in enumerate(lowered) if o.startswith(text) or text.startswith(o)]
        if len(prefixed) == 1:
            return prefixed[0]
 
    scores = [difflib.SequenceMatcher(None, text, o).ratio() for o in lowered]
    ranked = sorted(scores, reverse=True)
    if ranked[0] >= 0.85 and ranked[0] - ranked[1] >= 0.05:
        return scores.index(ranked[0])
    return None
 
 
def embed_texts(texts: list[str]) -> list[list[float]]:
    vectors = embeddings.embed_documents(texts)
    return [[round(x, VECTOR_PRECISION) for x in vec] for vec in vectors]
 
 
def backfill_vectors(state: BookState, key: str) -> None:
    """Add vectors to existing answers that were generated without one."""
    for _, _, paragraph in iter_paragraphs(state):
        missing = [item for item in exercise_items(paragraph, key) if "vector" not in item]
        if not missing:
            continue
        for item, vector in zip(missing, embed_texts([i["answer"] for i in missing])):
            item["vector"] = vector
        print(f'[backfill] vectors added for {key} in {paragraph["id"]}')
        save_progress(state)
 
 
def paragraphs_complete(section: dict) -> bool:
    paragraphs = section.get("paragraphs") or []
    return len(paragraphs) == NUM_OF_PARAGRAPH and all(
        (p.get("content") or "").strip() for p in paragraphs
    )
 
 
def run_for_each_paragraph(
    state: BookState,
    chain,
    schema: type[BaseModel],
    process: Callable[[dict, dict], None],
    key: str,
    expected: int,
) -> BookState:
    """For each paragraph still missing `key` items: invoke, validate, process.
 
    Paragraphs that already hold `expected` items under exercises[key] are
    skipped, which is what makes a rerun resume where it stopped. Malformed
    model output is retried up to MAX_RETRIES times before aborting.
    """
    for lesson, section, paragraph in iter_paragraphs(state):
        if len(exercise_items(paragraph, key)) == expected:
            print(f'[skip] {key} already done for {paragraph["id"]}')
            continue
 
        inputs = paragraph_inputs(lesson, section, paragraph, state)
        last_error: Exception | None = None
 
        for attempt in range(1, MAX_RETRIES + 1):
            raw = None
            try:
                raw = chain.invoke(inputs)
                if raw is None:
                    raise ValueError("Model returned no JSON.")
                result = schema.model_validate(raw).model_dump()
                process(paragraph, result)
                break
            except (ValueError, KeyError) as exc:  # includes pydantic + parser errors
                last_error = exc
                print(
                    f'[retry {attempt}/{MAX_RETRIES}] {schema.__name__} '
                    f'for {paragraph["id"]}: {exc}'
                )
                if raw is not None:
                    print(f"  raw model output: {json.dumps(raw, ensure_ascii=False)[:800]}")
        else:
            raise RuntimeError(
                f'{schema.__name__} failed for {paragraph["id"]} '
                f"after {MAX_RETRIES} attempts"
            ) from last_error
 
        save_progress(state)
    return state
 
 
def require_count(
    items: list,
    expected: int,
    label: str,
    paragraph_id: str,
    *,
    allow_extra: bool = False,
) -> list:
    if len(items) < expected or (len(items) != expected and not allow_extra):
        raise ValueError(
            f"Expected {expected} {label} for {paragraph_id}, received {len(items)}"
        )
    if len(items) > expected:
        print(
            f"[trim] Keeping the first {expected} of {len(items)} generated "
            f"{label} for {paragraph_id}"
        )
    return items[:expected] if allow_extra else items
 
 
def ensure_exercises(paragraph: dict) -> dict:
    return paragraph.setdefault("exercises", {})
 
 
# ---------------------------------------------------------------------------
# Structure generation: lessons -> sections -> paragraphs
# ---------------------------------------------------------------------------
 
def generate_lessons(state: BookState) -> BookState:
    if state.get("lessons"):
        if state.get("outline"):
            validate_lessons_match_outline(state["lessons"], state["outline"])
        print("[skip] lessons already generated")
        return state
 
    if state.get("outline"):
        state["lessons"] = [
            {
                "id": f'{state.get("topic_code", "T01")}-L{lesson_index:02d}',
                "name": chapter["name"],
                "sections": [
                    {
                        "id": f'{state.get("topic_code", "T01")}-L{lesson_index:02d}-S{section_index:02d}',
                        "name": subtopic,
                        "paragraphs": [],
                    }
                    for section_index, subtopic in enumerate(
                        chapter["subtopics"], start=1
                    )
                ],
            }
            for lesson_index, chapter in enumerate(state["outline"], start=1)
        ]
        save_progress(state)
        return state

    chain = make_chain(
        LESSON_PROMPT, LessonListOutput, ["topic"],
        num_of_lesson=str(NUM_OF_LESSON),
    )
    result = chain.invoke({"topic": state["topic"]})
 
    lessons = [
        {
            "id": f'{state.get("topic_code", "T01")}-L{index:02d}',
            "name": lesson["name"],
            "sections": [],
        }
        for index, lesson in enumerate(result["lessons"], start=1)
    ]
 
    if len(lessons) != NUM_OF_LESSON:
        raise ValueError(f"Expected {NUM_OF_LESSON} lessons, received {len(lessons)}")
 
    state["lessons"] = lessons
    save_progress(state)
    return state
 
 
def generate_sections(state: BookState) -> BookState:
    if state.get("outline"):
        print("[skip] chapter and subtopic names supplied by outline")
        return state

    chain = make_chain(
        SECTION_PROMPT, SectionListOutput,
        ["topic", "lesson_id", "lesson_name"],
        num_of_section=str(NUM_OF_SECTION),
    )
 
    for lesson in state["lessons"]:
        if len(lesson.get("sections") or []) == NUM_OF_SECTION:
            print(f'[skip] sections already done for {lesson["id"]}')
            continue
 
        result = chain.invoke({
            "topic": state["topic"],
            "lesson_id": lesson["id"],
            "lesson_name": lesson["name"],
        })
 
        sections = [
            {"id": f'{lesson["id"]}-S{index:02d}', "name": section["name"], "paragraphs": []}
            for index, section in enumerate(result["sections"], start=1)
        ]
        require_count(sections, NUM_OF_SECTION, "sections", lesson["id"])
 
        lesson["sections"] = sections
        save_progress(state)
 
    return state
 
 
def generate_paragraphs(state: BookState) -> BookState:
    chain = make_chain(
        PARAGRAPH_PROMPT, ParagraphListOutput,
        ["topic", "lesson_name", "section_id", "section_name"],
        num_of_paragraph=str(NUM_OF_PARAGRAPH),
    )
 
    for lesson in state["lessons"]:
        for section in lesson["sections"]:
            if paragraphs_complete(section):
                print(f'[skip] paragraphs already done for {section["id"]}')
                continue
 
            result = chain.invoke({
                "topic": state["topic"],
                "lesson_name": lesson["name"],
                "section_id": section["id"],
                "section_name": section["name"],
            })
 
            paragraphs = [
                {
                    "id": f'{section["id"]}-P{index:02d}',
                    "content": paragraph["content"],
                    "exercises": {
                        "quizzes": [],
                        "fill_in_the_blanks": [],
                        "match_the_columns": [],
                        "true_false": [],
                        "short_answers": [],
                        "long_answers": [],
                    },
                }
                for index, paragraph in enumerate(result["paragraphs"], start=1)
            ]
            require_count(paragraphs, NUM_OF_PARAGRAPH, "paragraphs", section["id"])
 
            section["paragraphs"] = paragraphs
            save_progress(state)
 
    return state
 
 
# ---------------------------------------------------------------------------
# Assessment generation: one function (and prompt + schema) per type
# ---------------------------------------------------------------------------
 
def generate_quizzes(state: BookState) -> BookState:
    chain = make_chain(
        QUIZ_PROMPT, QuizListOutput, PARAGRAPH_INPUTS,
        num_of_quizzes=str(NUM_OF_QUIZZES),
    )
 
    def process(paragraph: dict, result: dict) -> None:
        items = require_count(result["quizzes"], NUM_OF_QUIZZES, "quizzes", paragraph["id"])
 
        quizzes = []
        seen_questions = set()
        for index, quiz in enumerate(items, start=1):
            question = quiz["question"].strip()
            normalized = " ".join(question.casefold().split())
            if normalized in seen_questions:
                raise ValueError(f'Duplicate quiz question generated for {paragraph["id"]}')
            seen_questions.add(normalized)
 
            options = [option.strip() for option in quiz["options"]]
            if len(options) != 4 or len({x.casefold() for x in options}) != 4:
                raise ValueError(
                    f'Quiz {index} for {paragraph["id"]} must have four unique options.'
                )
 
            answer_index = resolve_answer_index(options, quiz["answer"])
            if answer_index is None:
                raise ValueError(
                    f'Quiz {index} for {paragraph["id"]}: answer "{quiz["answer"]}" '
                    f"does not match any option."
                )
 
            quizzes.append({
                "id": f'{paragraph["id"]}-Q{index:02d}',
                "question": question,
                "options": options,
                "answer": answer_index,  # zero-based index
            })
 
        ensure_exercises(paragraph)["quizzes"] = quizzes
 
    return run_for_each_paragraph(
        state, chain, QuizListOutput, process, "quizzes", NUM_OF_QUIZZES
    )
 
 
def generate_fill_blanks(state: BookState) -> BookState:
    chain = make_chain(
        FILL_BLANK_PROMPT, FillBlankListOutput, PARAGRAPH_INPUTS,
        num_of_fill_blanks=str(NUM_OF_FILL_BLANKS),
    )
 
    def process(paragraph: dict, result: dict) -> None:
        items = require_count(
            result["fill_in_the_blanks"], NUM_OF_FILL_BLANKS,
            "fill_in_the_blanks", paragraph["id"],
        )
        exercises = []
        for index, item in enumerate(items, start=1):
            question = item["question"].strip()
            answer = item["answer"].strip()
            if "___" not in question:
                raise ValueError(
                    f'Fill-in-the-blank {index} for {paragraph["id"]} has no blank.'
                )
            if not answer:
                raise ValueError(
                    f'Fill-in-the-blank {index} for {paragraph["id"]} has an empty answer.'
                )
            exercises.append({
                "id": f'{paragraph["id"]}-FIB{index:02d}',
                "question": question,
                "answer": answer,
            })
        ensure_exercises(paragraph)["fill_in_the_blanks"] = exercises
 
    return run_for_each_paragraph(
        state, chain, FillBlankListOutput, process, "fill_in_the_blanks", NUM_OF_FILL_BLANKS
    )
 
 
def generate_match_columns(state: BookState) -> BookState:
    chain = make_chain(
        MATCH_COLUMNS_PROMPT, MatchColumnsListOutput, PARAGRAPH_INPUTS,
        num_of_match_pairs=str(NUM_OF_MATCH_PAIRS),
    )
 
    def process(paragraph: dict, result: dict) -> None:
        items = require_count(
            result["match_the_columns"], NUM_OF_MATCH_PAIRS,
            "match_the_columns", paragraph["id"],
        )
 
        if len({i["column_a"].strip().casefold() for i in items}) != len(items):
            raise ValueError(f'Duplicate column_a terms for {paragraph["id"]}')
        if len({i["column_b"].strip().casefold() for i in items}) != len(items):
            raise ValueError(f'Duplicate column_b matches for {paragraph["id"]}')
 
        exercises = []
        for index, item in enumerate(items, start=1):
            exercises.append({
                "id": f'{paragraph["id"]}-MT{index:02d}',
                "column_a": item["column_a"].strip(),
                "column_b": item["column_b"].strip(),
            })
        ensure_exercises(paragraph)["match_the_columns"] = exercises
 
    return run_for_each_paragraph(
        state, chain, MatchColumnsListOutput, process, "match_the_columns", NUM_OF_MATCH_PAIRS
    )
 
 
def generate_true_false(state: BookState) -> BookState:
    chain = make_chain(
        TRUE_FALSE_PROMPT, TrueFalseListOutput, PARAGRAPH_INPUTS,
        num_of_true_false=str(NUM_OF_TRUE_FALSE),
    )
 
    def process(paragraph: dict, result: dict) -> None:
        items = require_count(
            result["true_false"], NUM_OF_TRUE_FALSE, "true_false", paragraph["id"]
        )
        exercises = []
        for index, item in enumerate(items, start=1):
            if not isinstance(item["answer"], bool):
                raise ValueError(
                    f'True/false {index} for {paragraph["id"]} must have a boolean answer.'
                )
            exercises.append({
                "id": f'{paragraph["id"]}-TF{index:02d}',
                "statement": item["statement"].strip(),
                "answer": item["answer"],
            })
        ensure_exercises(paragraph)["true_false"] = exercises
 
    return run_for_each_paragraph(
        state, chain, TrueFalseListOutput, process, "true_false", NUM_OF_TRUE_FALSE
    )
 
 
def generate_short_answers(state: BookState) -> BookState:
    backfill_vectors(state, "short_answers")
    chain = make_chain(
        SHORT_ANSWER_PROMPT, ShortAnswerListOutput, PARAGRAPH_INPUTS,
        num_of_short_answers=str(NUM_OF_SHORT_ANSWERS),
    )
 
    def process(paragraph: dict, result: dict) -> None:
        items = require_count(
            result["short_answers"], NUM_OF_SHORT_ANSWERS, "short_answers", paragraph["id"]
        )
        answers = [item["answer"].strip() for item in items]
        vectors = embed_texts(answers)
        ensure_exercises(paragraph)["short_answers"] = [
            {
                "id": f'{paragraph["id"]}-SA{index:02d}',
                "question": item["question"].strip(),
                "answer": answer,
                "vector": vector,
            }
            for index, (item, answer, vector) in enumerate(zip(items, answers, vectors), start=1)
        ]
 
    return run_for_each_paragraph(
        state, chain, ShortAnswerListOutput, process, "short_answers", NUM_OF_SHORT_ANSWERS
    )
 
 
def generate_long_answers(state: BookState) -> BookState:
    backfill_vectors(state, "long_answers")
    chain = make_chain(
        LONG_ANSWER_PROMPT, LongAnswerListOutput, PARAGRAPH_INPUTS,
        num_of_long_answers=str(NUM_OF_LONG_ANSWERS),
    )
 
    def process(paragraph: dict, result: dict) -> None:
        items = require_count(
            result["long_answers"],
            NUM_OF_LONG_ANSWERS,
            "long_answers",
            paragraph["id"],
            allow_extra=True,
        )
        answers = [item["answer"].strip() for item in items]
        vectors = embed_texts(answers)
        ensure_exercises(paragraph)["long_answers"] = [
            {
                "id": f'{paragraph["id"]}-LA{index:02d}',
                "question": item["question"].strip(),
                "answer": answer,
                "vector": vector,
            }
            for index, (item, answer, vector) in enumerate(zip(items, answers, vectors), start=1)
        ]
 
    return run_for_each_paragraph(
        state, chain, LongAnswerListOutput, process, "long_answers", NUM_OF_LONG_ANSWERS
    )
 
 
# ---------------------------------------------------------------------------
# Merge + graph
# ---------------------------------------------------------------------------
 
def merge(state: BookState) -> BookState:
    state["book"] = merge_book(
        topic=state["topic"],
        topic_name=state.get("topic_name", state["topic"]),
        lessons=state["lessons"],
    )
    if isinstance(state["book"], dict):
        add_checksums(state["book"], recompute=True)
    save_book(state["book"], state["output_path"])
    return state
 
 
PIPELINE = [
    ("lesson", generate_lessons),
    ("section", generate_sections),
    ("paragraph", generate_paragraphs),
    ("quiz", generate_quizzes),
    ("fill_blanks", generate_fill_blanks),
    ("match_columns", generate_match_columns),
    ("true_false", generate_true_false),
    ("short_answers", generate_short_answers),
    ("long_answers", generate_long_answers),
    ("merge", merge),
]
 
 
def build_graph():
    graph = StateGraph(BookState)
    for name, fn in PIPELINE:
        graph.add_node(name, fn)
 
    graph.set_entry_point(PIPELINE[0][0])
    for (current, _), (following, _) in zip(PIPELINE, PIPELINE[1:]):
        graph.add_edge(current, following)
    graph.add_edge(PIPELINE[-1][0], END)
    return graph.compile()
 
 
def main() -> None:
    cli = argparse.ArgumentParser(
        description="Generate textbook content, quizzes, and paragraph exercises."
    )
    cli.add_argument("topic", help="Topic for the textbook")
    cli.add_argument("--topic-name", default=None, help="Display name for the topic")
    cli.add_argument("--output", default="book.json", help="Output JSON file")
    cli.add_argument(
        "--outline",
        default=None,
        help="JSON file with fixed chapter names and subtopics",
    )
    cli.add_argument(
        "--topic-code", default="T01",
        help="Prefix for generated ids (default T01). Use a different code per topic "
             "so ids stay unique when several books are loaded into one database.",
    )
    cli.add_argument(
        "--fresh", action="store_true",
        help="Ignore any existing output file and start from scratch",
    )
    args = cli.parse_args()
    outline_data = load_outline(args.outline) if args.outline else None
    if (
        outline_data
        and outline_data.get("topic")
        and outline_data["topic"].strip().casefold() != args.topic.strip().casefold()
    ):
        raise SystemExit(
            f'Outline topic "{outline_data["topic"]}" does not match "{args.topic}".'
        )
 
    initial_state: BookState = {
        "topic": args.topic,
        "topic_name": (
            args.topic_name
            or (outline_data.get("name") if outline_data else None)
            or args.topic
        ),
        "topic_code": args.topic_code,
        "output_path": args.output,
        "outline": outline_data["chapters"] if outline_data else [],
        "lessons": [] if args.fresh else load_progress(args.output, args.topic),
    }
 
    save_progress(initial_state)
    build_graph().invoke(initial_state)
    print(f"Book generated: {args.output}")
 
 
if __name__ == "__main__":
    main()
 