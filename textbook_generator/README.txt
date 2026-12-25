Install dependencies:
    pip install -r requirements.txt

Ensure Ollama is running and the model is available:
    ollama pull ministral-3:3b

Run a general topic:
    python main.py "Introduction to Machine Learning" --output book.json

Run with a fixed chapter/subtopic outline:
    python main.py "environmental studies" \
        --outline environmental_studies_outline.json \
        --output environmental_studies_book.json \
        --topic-code T02 \
        --fresh

Load the generated Environmental Studies book into LearnZy's tenant database:
    python load_to_postgres.py environmental_studies_book.json \
        --host localhost \
        --port 5432 \
        --user zainab \
        --dbname tenanta \
        --schema tenanta

The loader creates the database only if missing, creates the tenant schema if missing,
and creates/updates the textbook tables inside that schema. For a LearnZy tenant whose
schema or database differs, pass --schema and --dbname explicitly.

Generation order:
    1. Generate lesson titles and sections, or use the supplied outline.
    2. For each section, generate its paragraphs.
    3. Generate assessments for each paragraph.
    4. Validate and save the completed hierarchy.

Edit NUM_OF_LESSON, NUM_OF_SECTION, and NUM_OF_PARAGRAPH in main.py to change the requested counts.
