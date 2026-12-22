import json
from typing import TypedDict, List, Dict

from langgraph.graph import StateGraph

from langchain_core.prompts import PromptTemplate
from langchain_core.output_parsers import JsonOutputParser

from langchain_ollama import ChatOllama

from schemas import *
from prompts import *
from utils import *

NUM_OF_LESSON = 1
NUM_OF_SECTION = 1
NUM_OF_PARAGRAPH = 2

model_name = "ministral-3:3b"
llm = ChatOllama(model=model_name)

# -------------------
# Planner Node
# -------------------

def generate_lessons(state: TopicNode):

    parser = JsonOutputParser(pydantic_object=TopicNode)

    prompt = PromptTemplate(
        template=LESSON_PROMPT,
        input_variables=["topic"],
        partial_variables={
            "num_of_lesson": str(NUM_OF_LESSON),
            "num_of_section": str(NUM_OF_SECTION),
            "num_of_paragraph": str(NUM_OF_PARAGRAPH),
            "format_instructions": parser.get_format_instructions()
        },
    )

    chain = prompt | llm | parser

    result = chain.invoke({
        "topic": state["topic"]
    })

    state["lessons"] = result["lessons"]

    return state


# -------------------
# Structure Generator
# -------------------

def generate_section(state: BookState):

    parser = JsonOutputParser(pydantic_object=SectionListOutput)

    prompt = PromptTemplate(
        template=SECTION_PROMPT,
        input_variables=["topic", "lessons"],
        partial_variables={
            "num_of_lesson": str(NUM_OF_LESSON),
            "num_of_section": str(NUM_OF_SECTION),
            "num_of_paragraph": str(NUM_OF_PARAGRAPH),
            "format_instructions": parser.get_format_instructions()
        },
    )

    chain = prompt | llm | parser

    result = chain.invoke({
        "topic": state["topic"],
        "lessons": state["lessons"]
    })

    nodes = []

    for n in result["nodes"]:
        nodes.append({
            "id": n["id"],
            "lesson": n["lesson"],
            "content": n["content"]
        })

    state["sections"] = nodes

    print("STRUCTURE RESULT:", result)
    return state


# -------------------
# Paragraph Generator
# -------------------

def expand_sections(state: BookState):

    parser = JsonOutputParser(pydantic_object=ParagraphOutput)

    prompt = PromptTemplate(
        template=PARAGRAPH_PROMPT,
        input_variables=[
            "topic",
            "lesson",
            "section_id",
            "section_title"],
        partial_variables={
            "num_of_lesson": str(NUM_OF_LESSON),
            "num_of_section": str(NUM_OF_SECTION),
            "num_of_paragraph": str(NUM_OF_PARAGRAPH),
            "format_instructions": parser.get_format_instructions()
        },
    )

    chain = prompt | llm | parser

    # sections = extract_sections(state["sections"])
    sections = state["sections"]
    paragraphs = []
    for sec in sections:

        result = chain.invoke({
            "topic": state["topic"],
            "lesson": sec["lesson"],
            "section_id": sec["id"],
            "section_title": sec["content"]
        })

        for para in result["paragraphs"]:
            paragraphs.append({
                "id": para["id"],
                "content": para["content"]
            })

    state["paragraphs"] = paragraphs

    return state


# -------------------
# Merge Node
# -------------------

def merge(state: BookState):

    state["book"] = merge_book(
        state["section"],
        state["paragraphs"]
    )

    return state


# -------------------
# Build Graph
# -------------------

def build_graph():

    graph = StateGraph(BookState)

    graph.add_node("lesson", generate_lessons)
    graph.add_node("section", generate_section)
    graph.add_node("expand", expand_sections)
    graph.add_node("merge", merge)

    graph.set_entry_point("lesson")

    graph.add_edge("lesson", "section")
    graph.add_edge("section", "expand")
    graph.add_edge("expand", "merge")

    return graph.compile()