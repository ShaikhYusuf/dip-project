import argparse
from typing import Any, TypedDict

from langchain_core.output_parsers import JsonOutputParser
from langchain_core.prompts import PromptTemplate
from langchain_ollama import ChatOllama
from langgraph.graph import END, StateGraph

from prompts import LESSON_PROMPT, PARAGRAPH_PROMPT, SECTION_PROMPT
from schemas import LessonListOutput, ParagraphListOutput, SectionListOutput
from utils import merge_book, save_book

NUM_OF_LESSON = 1
NUM_OF_SECTION = 3
NUM_OF_PARAGRAPH = 2
MODEL_NAME = "ministral-3:3b"


class BookState(TypedDict, total=False):
    topic: str
    topic_name: str
    output_path: str
    lessons: list[dict[str, Any]]
    book: dict[str, Any]


llm = ChatOllama(model=MODEL_NAME, temperature=0.3)


def save_progress(state: BookState) -> None:
    """Overwrite the same JSON file with the latest completed generation state."""
    progress = {
        "topic": state["topic"],
        "name": state.get("topic_name", state["topic"]),
        "lessons": state.get("lessons", []),
    }
    save_book(progress, state["output_path"])


def generate_lessons(state: BookState) -> BookState:
    parser = JsonOutputParser(pydantic_object=LessonListOutput)
    prompt = PromptTemplate(
        template=LESSON_PROMPT,
        input_variables=["topic"],
        partial_variables={
            "num_of_lesson": str(NUM_OF_LESSON),
            "format_instructions": parser.get_format_instructions(),
        },
    )
    result = (prompt | llm | parser).invoke({"topic": state["topic"]})

    lessons = []
    for index, lesson in enumerate(result["lessons"], start=1):
        lessons.append({
            "id": f"T01-L{index:02d}",
            "name": lesson["name"],
            "sections": [],
        })

    if len(lessons) != NUM_OF_LESSON:
        raise ValueError(f"Expected {NUM_OF_LESSON} lessons, received {len(lessons)}")

    state["lessons"] = lessons
    # Save immediately after the lesson-generation stage.
    save_progress(state)
    return state


def generate_sections(state: BookState) -> BookState:
    parser = JsonOutputParser(pydantic_object=SectionListOutput)
    prompt = PromptTemplate(
        template=SECTION_PROMPT,
        input_variables=["topic", "lesson_id", "lesson_name"],
        partial_variables={
            "num_of_section": str(NUM_OF_SECTION),
            "format_instructions": parser.get_format_instructions(),
        },
    )
    chain = prompt | llm | parser

    for lesson in state["lessons"]:
        result = chain.invoke({
            "topic": state["topic"],
            "lesson_id": lesson["id"],
            "lesson_name": lesson["name"],
        })

        sections = []
        for index, section in enumerate(result["sections"], start=1):
            sections.append({
                "id": f'{lesson["id"]}-S{index:02d}',
                "name": section["name"],
                "paragraphs": [],
            })

        if len(sections) != NUM_OF_SECTION:
            raise ValueError(
                f'Expected {NUM_OF_SECTION} sections for {lesson["id"]}, '
                f'received {len(sections)}'
            )

        lesson["sections"] = sections
        # Save after each lesson's sections are generated.
        save_progress(state)

    return state


def generate_paragraphs(state: BookState) -> BookState:
    parser = JsonOutputParser(pydantic_object=ParagraphListOutput)
    prompt = PromptTemplate(
        template=PARAGRAPH_PROMPT,
        input_variables=["topic", "lesson_name", "section_id", "section_name"],
        partial_variables={
            "num_of_paragraph": str(NUM_OF_PARAGRAPH),
            "format_instructions": parser.get_format_instructions(),
        },
    )
    chain = prompt | llm | parser

    for lesson in state["lessons"]:
        for section in lesson["sections"]:
            result = chain.invoke({
                "topic": state["topic"],
                "lesson_name": lesson["name"],
                "section_id": section["id"],
                "section_name": section["name"],
            })

            paragraphs = []
            for index, paragraph in enumerate(result["paragraphs"], start=1):
                paragraphs.append({
                    "id": f'{section["id"]}-P{index:02d}',
                    "content": paragraph["content"],
                })

            if len(paragraphs) != NUM_OF_PARAGRAPH:
                raise ValueError(
                    f'Expected {NUM_OF_PARAGRAPH} paragraphs for {section["id"]}, '
                    f'received {len(paragraphs)}'
                )

            section["paragraphs"] = paragraphs
            # Save after each section's paragraphs are generated.
            save_progress(state)

    return state


def merge(state: BookState) -> BookState:
    state["book"] = merge_book(
        topic=state["topic"],
        topic_name=state.get("topic_name", state["topic"]),
        lessons=state["lessons"],
    )
    # Replace the progress JSON with the validated final book.
    save_book(state["book"], state["output_path"])
    return state


def build_graph():
    graph = StateGraph(BookState)
    graph.add_node("lesson", generate_lessons)
    graph.add_node("section", generate_sections)
    graph.add_node("paragraph", generate_paragraphs)
    graph.add_node("merge", merge)

    graph.set_entry_point("lesson")
    graph.add_edge("lesson", "section")
    graph.add_edge("section", "paragraph")
    graph.add_edge("paragraph", "merge")
    graph.add_edge("merge", END)
    return graph.compile()


def main() -> None:
    cli = argparse.ArgumentParser(
        description="Generate a hierarchical textbook and save progress incrementally."
    )
    cli.add_argument("topic", help="Topic for the textbook")
    cli.add_argument("--topic-name", default=None, help="Display name for the topic")
    cli.add_argument("--output", default="book.json", help="Output JSON file")
    args = cli.parse_args()

    initial_state: BookState = {
        "topic": args.topic,
        "topic_name": args.topic_name or args.topic,
        "output_path": args.output,
        "lessons": [],
    }

    # Create/overwrite the target file before generation starts. Every node then
    # updates this exact file, so partial work remains available after a failure.
    save_progress(initial_state)

    result = build_graph().invoke(initial_state)
    print(f"Book generated: {args.output}")


if __name__ == "__main__":
    main()
