LESSON_PROMPT = """
You are an expert textbook planner. Create exactly {num_of_lesson} lessons for the topic.

Requirements:
- Give each lesson a concise, meaningful textbook lesson title in `name`.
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
- Do not generate paragraphs at this stage.
- Return only the JSON object matching the schema.

Topic: {topic}
Lesson ID: {lesson_id}
Lesson title: {lesson_name}

{format_instructions}
"""


PARAGRAPH_PROMPT = """
You are an expert textbook author. Write exactly {num_of_paragraph} substantial,
informative paragraphs for the section below.

Requirements:
- Stay focused on the topic, lesson, and section.
- Make the paragraphs coherent, accurate, and useful for a textbook.
- Each paragraph must add meaningful information and avoid repeating the others.
- Return only the JSON object matching the schema.

Topic: {topic}
Lesson: {lesson_name}
Section ID: {section_id}
Section title: {section_name}

{format_instructions}
"""


# ---------------------------------------------------------------------------
# Shared context block used by every paragraph-level assessment prompt.
# It is plain string concatenation (not an f-string), so the {placeholders}
# are filled in later by PromptTemplate.
# ---------------------------------------------------------------------------
_PARAGRAPH_CONTEXT = """
Context:
Topic: {topic}
Lesson: {lesson_name}
Section ID: {section_id}
Section title: {section_name}
Paragraph ID: {paragraph_id}

Paragraph content:
{paragraph_content}
"""


QUIZ_PROMPT = (
    """
You are an expert educational assessment writer. Create exactly {num_of_quizzes}
unique multiple-choice quiz questions based only on the supplied textbook paragraph.
"""
    + _PARAGRAPH_CONTEXT
    + """
Requirements:
- Generate exactly {num_of_quizzes} distinct questions.
- Every question must assess meaningful knowledge or understanding from the paragraph.
- Do not repeat a question or test the same fact in different wording.
- Each question must have exactly four distinct answer options.
- Provide exactly one correct answer for each question.
- The `answer` must be only the letter of the correct option: "A" for the first option in
  `options`, "B" for the second, "C" for the third, "D" for the fourth.
- Check that the option you mark as correct is really correct according to the paragraph.
- The other three options must be plausible but incorrect based on the paragraph.
- Do not use "all of the above" or "none of the above".
- Do not include explanations or hints.
- Use only information supported by the paragraph.
- Return only the JSON object matching the schema.

Example of the required output shape (content is illustrative only):
{{"quizzes": [
  {{"question": "Which gas do plants absorb for photosynthesis?",
    "options": ["Oxygen", "Carbon dioxide", "Nitrogen", "Helium"],
    "answer": "B"}}
]}}

{format_instructions}
"""
)


FILL_BLANK_PROMPT = (
    """
You are an expert textbook assessment designer. Create exactly {num_of_fill_blanks}
fill-in-the-blank questions based only on the supplied textbook paragraph.
"""
    + _PARAGRAPH_CONTEXT
    + """
Requirements:
- Write a complete sentence with exactly one meaningful blank represented by "__________".
- The `answer` must be the exact missing word or phrase.
- Do not create a blank where multiple answers could reasonably fit.
- Each item must test a different fact; do not repeat facts.
- Do not introduce facts that are not supported by the paragraph.
- Avoid clues that reveal the answers to other items.
- Every item MUST contain both a `question` key and an `answer` key.
- Return only the JSON object matching the schema.

Example of the required output shape (content is illustrative only):
{{"fill_in_the_blanks": [
  {{"question": "Plants make food through a process called __________.", "answer": "photosynthesis"}},
  {{"question": "The green pigment that absorbs sunlight is __________.", "answer": "chlorophyll"}}
]}}

{format_instructions}
"""
)


MATCH_COLUMNS_PROMPT = (
    """
You are an expert textbook assessment designer. Create exactly {num_of_match_pairs}
matching pairs for a match-the-columns exercise based only on the supplied textbook paragraph.
"""
    + _PARAGRAPH_CONTEXT
    + """
Requirements:
- Each item is one matching pair.
- `column_a` is the prompt or term shown in Column A.
- `column_b` is the corresponding definition, description, or match shown in Column B.
- Each item must contain only the keys `column_a` and `column_b`; do not add an answer key.
- Make all pairs distinct and ensure each match is unambiguous.
- Do not rely on item order to indicate the answer.
- Do not introduce facts that are not supported by the paragraph.
- Return only the JSON object matching the schema.

{format_instructions}
"""
)


TRUE_FALSE_PROMPT = (
    """
You are an expert textbook assessment designer. Create exactly {num_of_true_false}
true-or-false statements based only on the supplied textbook paragraph.
"""
    + _PARAGRAPH_CONTEXT
    + """
Requirements:
- Write clear factual statements based on the paragraph.
- The `answer` must be the boolean true or false (not a string).
- Include a balanced mix of true and false statements when the paragraph supports it.
- False statements must be clearly false, not merely debatable.
- Do not repeat the same fact in different wording.
- Do not introduce facts that are not supported by the paragraph.
- Return only the JSON object matching the schema.

{format_instructions}
"""
)


SHORT_ANSWER_PROMPT = (
    """
You are an expert textbook assessment designer. Create exactly {num_of_short_answers}
short-answer questions based only on the supplied textbook paragraph.
"""
    + _PARAGRAPH_CONTEXT
    + """
Requirements:
- Ask a focused question answerable in one or two sentences.
- Provide a concise model answer in text in `answer`.
- Each question must test a different fact or idea.
- Do not introduce facts that are not supported by the paragraph.
- Avoid ambiguity.
- Return only the JSON object matching the schema.

{format_instructions}
"""
)


LONG_ANSWER_PROMPT = (
    """
You are an expert textbook assessment designer. Create exactly {num_of_long_answers}
long-answer question(s) based only on the supplied textbook paragraph.
"""
    + _PARAGRAPH_CONTEXT
    + """
Requirements:
- Ask an open-ended question that requires a structured, explanatory response.
- Provide a complete model answer in text in `answer`, based only on the paragraph.
- The answer should be proportionate to the information available; do not invent unsupported detail.
- If there is more than one question, each must cover a different aspect of the paragraph.
- Return only the JSON object matching the schema.

{format_instructions}
"""
)