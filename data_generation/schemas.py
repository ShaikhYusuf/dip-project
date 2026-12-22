from pydantic import BaseModel
from typing import List

class ParagraphNode(BaseModel):
    id: str
    content: str

class SubSectionNode(BaseModel):
    id: str
    name: str
    paragraphs: List[ParagraphNode]

class SectionNode(BaseModel):
    id: str
    name: str
    subsection: List[SubSectionNode]

class LessonNode(BaseModel):
    id: str
    name: str
    sections: List[SectionNode]

class TopicNode(BaseModel):
    topic: str
    name: str
    lessons: List[LessonNode]
