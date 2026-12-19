from typing import List

from pydantic import BaseModel, Field, field_validator, model_validator


# ---------------------------------------------------------------------------
# Assessment item schemas (what the LLM returns; ids are added in code)
# ---------------------------------------------------------------------------

class QuizItem(BaseModel):
    question: str
    options: List[str] = Field(min_length=4, max_length=4)
    answer: str

    @field_validator("options")
    @classmethod
    def options_must_be_unique(cls, options: List[str]) -> List[str]:
        if len({option.strip().casefold() for option in options}) != 4:
            raise ValueError("Quiz options must be unique.")
        return options

    @model_validator(mode="after")
    def answer_must_match_an_option(self):
        if self.answer.strip().casefold() not in {
            option.strip().casefold() for option in self.options
        }:
            raise ValueError("The answer must match one of the four options.")
        return self


class FillBlankItem(BaseModel):
    question: str
    answer: str


class MatchPairItem(BaseModel):
    column_a: str
    column_b: str
    answer: str

    @model_validator(mode="after")
    def answer_must_match_column_b(self):
        if self.answer.strip().casefold() != self.column_b.strip().casefold():
            raise ValueError("The answer must equal the text of column_b.")
        return self


class TrueFalseItem(BaseModel):
    statement: str
    answer: bool


class ShortAnswerItem(BaseModel):
    question: str
    answer: str


class LongAnswerItem(BaseModel):
    question: str
    answer: str


# ---------------------------------------------------------------------------
# List wrappers: one per generation step
# ---------------------------------------------------------------------------

class QuizListOutput(BaseModel):
    quizzes: List[QuizItem]


class FillBlankListOutput(BaseModel):
    fill_in_the_blanks: List[FillBlankItem]


class MatchColumnsListOutput(BaseModel):
    match_the_columns: List[MatchPairItem]


class TrueFalseListOutput(BaseModel):
    true_false: List[TrueFalseItem]


class ShortAnswerListOutput(BaseModel):
    short_answers: List[ShortAnswerItem]


class LongAnswerListOutput(BaseModel):
    long_answers: List[LongAnswerItem]


# ---------------------------------------------------------------------------
# Planning-stage schemas (lesson / section / paragraph generation)
# ---------------------------------------------------------------------------

class LessonItem(BaseModel):
    name: str


class SectionItem(BaseModel):
    name: str


class ParagraphItem(BaseModel):
    content: str


class LessonListOutput(BaseModel):
    lessons: List[LessonItem]


class SectionListOutput(BaseModel):
    sections: List[SectionItem]


class ParagraphListOutput(BaseModel):
    paragraphs: List[ParagraphItem]


# ---------------------------------------------------------------------------
# Final book structure (what ends up in the saved JSON)
# ---------------------------------------------------------------------------

class ParagraphNode(BaseModel):
    id: str
    content: str
    exercises: dict = Field(default_factory=dict)


class SectionNode(BaseModel):
    id: str
    name: str
    paragraphs: List[ParagraphNode] = Field(default_factory=list)


class LessonNode(BaseModel):
    id: str
    name: str
    sections: List[SectionNode] = Field(default_factory=list)


class TopicNode(BaseModel):
    topic: str
    name: str
    lessons: List[LessonNode] = Field(default_factory=list)