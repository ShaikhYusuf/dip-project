from typing import List, Optional
 
from pydantic import BaseModel, Field, field_validator
 
 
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
 
    # `answer` is a letter (A-D) or option text; main.resolve_answer_index()
    # converts it to a zero-based index, so it is not checked strictly here.
 
 
class FillBlankItem(BaseModel):
    question: str
    answer: str
 
 
class MatchPairItem(BaseModel):
    column_a: str
    column_b: str
 
 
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
    checksum: Optional[str] = None
 
 
class SectionNode(BaseModel):
    id: str
    name: str
    paragraphs: List[ParagraphNode] = Field(default_factory=list)
    checksum: Optional[str] = None
 
 
class LessonNode(BaseModel):
    id: str
    name: str
    sections: List[SectionNode] = Field(default_factory=list)
    checksum: Optional[str] = None
 
 
class TopicNode(BaseModel):
    topic: str
    name: str
    lessons: List[LessonNode] = Field(default_factory=list)
    checksum: Optional[str] = None
 
 
# ---------------------------------------------------------------------------
# Strict models for the finished JSON file (used by load_to_postgres.py).
# Unlike the *Node models above, every exercise item is fully typed, so a
# malformed file is rejected before anything is written to the database.
# ---------------------------------------------------------------------------
 
class QuizRecord(BaseModel):
    id: str
    question: str
    options: List[str] = Field(min_length=4, max_length=4)
    answer: int = Field(ge=0, le=3)  # zero-based index into `options`
    checksum: Optional[str] = None
 
 
class FillBlankRecord(BaseModel):
    id: str
    question: str
    answer: str
    checksum: Optional[str] = None
 
 
class MatchPairRecord(BaseModel):
    id: str
    column_a: str
    column_b: str
    checksum: Optional[str] = None
 
 
class TrueFalseRecord(BaseModel):
    id: str
    statement: str
    answer: bool
    checksum: Optional[str] = None
 
 
class ShortAnswerRecord(BaseModel):
    id: str
    question: str
    answer: str
    vector: List[float] = Field(min_length=1)
    checksum: Optional[str] = None
 
 
class LongAnswerRecord(BaseModel):
    id: str
    question: str
    answer: str
    vector: List[float] = Field(min_length=1)
    checksum: Optional[str] = None
 
 
class ExerciseSetRecord(BaseModel):
    quizzes: List[QuizRecord] = Field(default_factory=list)
    fill_in_the_blanks: List[FillBlankRecord] = Field(default_factory=list)
    match_the_columns: List[MatchPairRecord] = Field(default_factory=list)
    true_false: List[TrueFalseRecord] = Field(default_factory=list)
    short_answers: List[ShortAnswerRecord] = Field(default_factory=list)
    long_answers: List[LongAnswerRecord] = Field(default_factory=list)
 
 
class ParagraphRecord(BaseModel):
    id: str
    content: str
    exercises: ExerciseSetRecord = Field(default_factory=ExerciseSetRecord)
    checksum: Optional[str] = None
 
 
class SectionRecord(BaseModel):
    id: str
    name: str
    paragraphs: List[ParagraphRecord] = Field(default_factory=list)
    checksum: Optional[str] = None
 
 
class LessonRecord(BaseModel):
    id: str
    name: str
    sections: List[SectionRecord] = Field(default_factory=list)
    checksum: Optional[str] = None
 
 
class BookRecord(BaseModel):
    topic: str
    name: str
    lessons: List[LessonRecord] = Field(default_factory=list)
    checksum: Optional[str] = None
 