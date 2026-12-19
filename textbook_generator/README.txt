Install dependencies:
    pip install -r requirements.txt

Ensure Ollama is running and the model is available:
    ollama pull ministral-3:3b

Run:
    python main.py "Introduction to Machine Learning" --output book.json

Generation order:
    1. Generate all lesson titles for the topic.
    2. For each lesson, generate its sections.
    3. For each section, generate its paragraphs.
    4. Validate and save the completed hierarchy.

Edit NUM_OF_LESSON, NUM_OF_SECTION, and NUM_OF_PARAGRAPH in main.py to change the requested counts.
