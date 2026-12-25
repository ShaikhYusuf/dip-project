import unittest
from unittest.mock import patch

import main


class OutlineGenerationTests(unittest.TestCase):
    def test_environmental_studies_outline_builds_fixed_chapters_and_subtopics(self):
        outline = main.load_outline("environmental_studies_outline.json")
        state = {
            "topic": outline["topic"],
            "topic_code": "T02",
            "topic_name": outline["name"],
            "output_path": "unused.json",
            "outline": outline["chapters"],
            "lessons": [],
        }

        with patch.object(main, "save_progress"):
            main.generate_lessons(state)
            main.generate_sections(state)

        main.validate_lessons_match_outline(state["lessons"], outline["chapters"])
        self.assertEqual(len(state["lessons"]), 3)
        self.assertEqual(
            [len(lesson["sections"]) for lesson in state["lessons"]],
            [5, 5, 5],
        )

    def test_existing_lesson_structure_must_match_outline(self):
        with self.assertRaises(SystemExit):
            main.validate_lessons_match_outline(
                [{"name": "Different chapter", "sections": []}],
                [{"name": "Environment", "subtopics": ["Components"]}],
            )

    def test_long_answer_overgeneration_is_capped_to_requested_count(self):
        selected = main.require_count(
            ["first", "extra"],
            1,
            "long_answers",
            "T02-L01-S01-P01",
            allow_extra=True,
        )
        self.assertEqual(selected, ["first"])


if __name__ == "__main__":
    unittest.main()
