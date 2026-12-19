from typing import List
from pydantic import BaseModel, Field


class ParagraphNode(BaseModel):
    id: str
    content: str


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


# Small response schemas used at each generation stage.
class LessonListOutput(BaseModel):
    lessons: List[LessonNode]


class SectionListOutput(BaseModel):
    sections: List[SectionNode]


class ParagraphListOutput(BaseModel):
    paragraphs: List[ParagraphNode]
