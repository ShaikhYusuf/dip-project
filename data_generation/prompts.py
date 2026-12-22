
LESSON_PROMPT = """
You are an expert textbook planner.

Rules:
1. Each topic MUST contain {num_of_lesson} lesson only.

Topic:
{topic}

{format_instructions}
"""


SECTION_PROMPT = """
Generate a hierarchical textbook structure.

Hierarchy rules:

T = Topic
L = Lesson
S = Section

Rules:
1. Each lesson MUST contain {num_of_section} sections.
2. Sections MUST follow this format:

T01-L01-S01
T01-L01-S02
T01-L01-S03

4. Every lesson must have its own sections.

Example structure pattern:

T01
T01-L01
T01-L01-S01
T01-L01-S02
T01-L01-S03
T01-L02
T01-L02-S01
T01-L02-S02
T01-L02-S03

Topic:
{topic}

Lessons:
{lessons}

{format_instructions}
"""


PARAGRAPH_PROMPT = """
Write detailed paragraphs for a section.

Topic:
{topic}

Lessons:
{lesson}

Section ID:
{section_id}

Section Title:
{section_title}

Each paragraph must follow the following format:

T01-L01-S01-P01
T01-L01-S01-P02

{format_instructions}
"""