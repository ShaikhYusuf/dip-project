LESSON_PROMPT = """
You are an expert textbook planner. Create exactly {num_of_lesson} lessons for the topic.

Requirements:
- Give each lesson a concise, meaningful textbook lesson title in `name`.
- Use the lesson IDs supplied by the required pattern: T01-L01, T01-L02, and so on.
- Do not generate sections or paragraphs at this stage.
- Return only the JSON object matching the schema.

Topic: {topic}

{format_instructions}
"""


SECTION_PROMPT = """
You are an expert textbook planner. Create exactly {num_of_section} sections for the given lesson.

Requirements:
- Sections must be specific to the supplied topic and lesson.
- Give each section a concise, meaningful title in `name`.
- Use IDs in the form {lesson_id}-S01, {lesson_id}-S02, and so on.
- Do not generate paragraphs at this stage. Return an empty paragraphs list for every section.
- Return only the JSON object matching the schema.

Topic: {topic}
Lesson ID: {lesson_id}
Lesson title: {lesson_name}

{format_instructions}
"""


PARAGRAPH_PROMPT = """
You are an expert textbook author. Write exactly {num_of_paragraph} substantial, informative paragraphs for the section below.

Requirements:
- Stay focused on the topic, lesson, and section.
- Make the paragraphs coherent, accurate, and useful for a textbook.
- Each paragraph must add meaningful information and avoid repeating the others.
- Use paragraph IDs in the form {section_id}-P01, {section_id}-P02, and so on.
- Return only the JSON object matching the schema.

Topic: {topic}
Lesson: {lesson_name}
Section ID: {section_id}
Section title: {section_name}

{format_instructions}
"""
