import argparse
import json
import os
from typing import Any, Callable, Iterator, TypedDict

from langchain_core.output_parsers import JsonOutputParser
from langchain_core.prompts import PromptTemplate
from langchain_ollama import ChatOllama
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
from utils import merge_book, save_book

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

PARAGRAPH_INPUTS = [
    "topic", "lesson_name", "section_id", "section_name",
    "paragraph_id", "paragraph_content",
]


class BookState(TypedDict, total=False):
    topic: str
    topic_name: str
    output_path: str
    lessons: list[dict[str, Any]]
    book: dict[str, Any]


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------

def save_progress(state: BookState) -> None:
    progress = {
        "topic": state["topic"],
        "name": state.get("topic_name", state["topic"]),
        "lessons": state.get("lessons", []),
    }
    save_book(progress, state["output_path"])


def make_chain(template: str, schema, input_variables: list[str], **partials: str):
    """Build prompt | llm | parser for a given prompt template and output schema."""
    parser = JsonOutputParser(pydantic_object=schema)
    prompt = PromptTemplate(
        template=template,
        input_variables=input_variables,
        partial_variables={
            **partials,
            "format_instructions": parser.get_format_instructions(),
        },
    )
    llm = ChatOllama(
        model=MODEL_NAME, temperature=0.3, format=schema.model_json_schema()
    )
    return prompt | llm | parser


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

    return lessons


def exercise_items(paragraph: dict, key: str) -> list:
    return paragraph.get("exercises", {}).get(key) or []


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


def require_count(items: list, expected: int, label: str, paragraph_id: str) -> list:
    if len(items) != expected:
        raise ValueError(
            f"Expected {expected} {label} for {paragraph_id}, received {len(items)}"
        )
    return items


def ensure_exercises(paragraph: dict) -> dict:
    return paragraph.setdefault("exercises", {})


# ---------------------------------------------------------------------------
# Structure generation: lessons -> sections -> paragraphs
# ---------------------------------------------------------------------------

def generate_lessons(state: BookState) -> BookState:
    if state.get("lessons"):
        print("[skip] lessons already generated")
        return state

    chain = make_chain(
        LESSON_PROMPT, LessonListOutput, ["topic"],
        num_of_lesson=str(NUM_OF_LESSON),
    )
    result = chain.invoke({"topic": state["topic"]})

    lessons = [
        {"id": f"T01-L{index:02d}", "name": lesson["name"], "sections": []}
        for index, lesson in enumerate(result["lessons"], start=1)
    ]

    if len(lessons) != NUM_OF_LESSON:
        raise ValueError(f"Expected {NUM_OF_LESSON} lessons, received {len(lessons)}")

    state["lessons"] = lessons
    save_progress(state)
    return state


def generate_sections(state: BookState) -> BookState:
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

            answer = quiz["answer"].strip()
            if answer.casefold() not in {x.casefold() for x in options}:
                raise ValueError(f'Quiz answer for {paragraph["id"]} must match an option.')

            quizzes.append({
                "id": f'{paragraph["id"]}-Q{index:02d}',
                "question": question,
                "options": options,
                "answer": answer,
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
            if item["answer"].strip().casefold() != item["column_b"].strip().casefold():
                raise ValueError(
                    f'Match pair {index} for {paragraph["id"]}: answer must equal column_b.'
                )
            exercises.append({
                "id": f'{paragraph["id"]}-MT{index:02d}',
                "column_a": item["column_a"].strip(),
                "column_b": item["column_b"].strip(),
                "answer": item["answer"].strip(),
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
    chain = make_chain(
        SHORT_ANSWER_PROMPT, ShortAnswerListOutput, PARAGRAPH_INPUTS,
        num_of_short_answers=str(NUM_OF_SHORT_ANSWERS),
    )

    def process(paragraph: dict, result: dict) -> None:
        items = require_count(
            result["short_answers"], NUM_OF_SHORT_ANSWERS, "short_answers", paragraph["id"]
        )
        ensure_exercises(paragraph)["short_answers"] = [
            {
                "id": f'{paragraph["id"]}-SA{index:02d}',
                "question": item["question"].strip(),
                "answer": item["answer"].strip(),
            }
            for index, item in enumerate(items, start=1)
        ]

    return run_for_each_paragraph(
        state, chain, ShortAnswerListOutput, process, "short_answers", NUM_OF_SHORT_ANSWERS
    )


def generate_long_answers(state: BookState) -> BookState:
    chain = make_chain(
        LONG_ANSWER_PROMPT, LongAnswerListOutput, PARAGRAPH_INPUTS,
        num_of_long_answers=str(NUM_OF_LONG_ANSWERS),
    )

    def process(paragraph: dict, result: dict) -> None:
        items = require_count(
            result["long_answers"], NUM_OF_LONG_ANSWERS, "long_answers", paragraph["id"]
        )
        ensure_exercises(paragraph)["long_answers"] = [
            {
                "id": f'{paragraph["id"]}-LA{index:02d}',
                "question": item["question"].strip(),
                "answer": item["answer"].strip(),
            }
            for index, item in enumerate(items, start=1)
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
        "--fresh", action="store_true",
        help="Ignore any existing output file and start from scratch",
    )
    args = cli.parse_args()

    initial_state: BookState = {
        "topic": args.topic,
        "topic_name": args.topic_name or args.topic,
        "output_path": args.output,
        "lessons": [] if args.fresh else load_progress(args.output, args.topic),
    }

    save_progress(initial_state)
    build_graph().invoke(initial_state)
    print(f"Book generated: {args.output}")


if __name__ == "__main__":
    main()