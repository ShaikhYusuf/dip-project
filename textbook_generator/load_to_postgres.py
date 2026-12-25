"""Load a generated textbook JSON file into PostgreSQL.
 
- Creates the database if it does not exist.
- Creates the tables if they do not exist.
- Inserts rows that are new and updates rows whose checksum changed.
  Rows whose checksum is unchanged are left untouched.
- Computes any checksum that is missing from the JSON (see checksums.py).
 
Usage:
    pip install "psycopg[binary]" pydantic
    export PGPASSWORD=...            # preferred over --password
    python load_to_postgres.py book.json --host localhost --user postgres --dbname tenanta --schema tenanta
"""
import argparse
import json
import os
from collections import defaultdict
from typing import Any, NamedTuple
 
import psycopg
from psycopg import sql
from pydantic import ValidationError
 
from checksums import add_checksums
from schemas import BookRecord
 
 
class Table(NamedTuple):
    name: str
    key: str                  # primary-key column
    columns: tuple[str, ...]  # every column written by the loader (key first)
 
 
# Exercise tables: JSON key == table name -> content columns (besides id/paragraph_id/checksum)
EXERCISE_COLUMNS: dict[str, tuple[str, ...]] = {
    "quizzes": ("question", "options", "answer"),
    "fill_in_the_blanks": ("question", "answer"),
    "match_the_columns": ("column_a", "column_b"),
    "true_false": ("statement", "answer"),
    "short_answers": ("question", "answer", "vector"),
    "long_answers": ("question", "answer", "vector"),
}
 
# Parents before children, so foreign keys are always satisfied.
TABLES: list[Table] = [
    Table("topics", "topic", ("topic", "name", "checksum")),
    Table("lessons", "id", ("id", "topic", "name", "checksum")),
    Table("sections", "id", ("id", "lesson_id", "name", "checksum")),
    Table("paragraphs", "id", ("id", "section_id", "content", "checksum")),
    *[
        Table(name, "id", ("id", "paragraph_id", *cols, "checksum"))
        for name, cols in EXERCISE_COLUMNS.items()
    ],
]
 
_TS = "created_at TIMESTAMPTZ NOT NULL DEFAULT now(), updated_at TIMESTAMPTZ NOT NULL DEFAULT now()"
 
DDL: list[str] = [
    f"""CREATE TABLE IF NOT EXISTS topics (
        topic TEXT PRIMARY KEY, name TEXT NOT NULL, checksum TEXT NOT NULL, {_TS})""",
    f"""CREATE TABLE IF NOT EXISTS lessons (
        id TEXT PRIMARY KEY,
        topic TEXT NOT NULL REFERENCES topics(topic) ON DELETE CASCADE,
        name TEXT NOT NULL, checksum TEXT NOT NULL, {_TS})""",
    f"""CREATE TABLE IF NOT EXISTS sections (
        id TEXT PRIMARY KEY,
        lesson_id TEXT NOT NULL REFERENCES lessons(id) ON DELETE CASCADE,
        name TEXT NOT NULL, checksum TEXT NOT NULL, {_TS})""",
    f"""CREATE TABLE IF NOT EXISTS paragraphs (
        id TEXT PRIMARY KEY,
        section_id TEXT NOT NULL REFERENCES sections(id) ON DELETE CASCADE,
        content TEXT NOT NULL, checksum TEXT NOT NULL, {_TS})""",
    f"""CREATE TABLE IF NOT EXISTS quizzes (
        id TEXT PRIMARY KEY,
        paragraph_id TEXT NOT NULL REFERENCES paragraphs(id) ON DELETE CASCADE,
        question TEXT NOT NULL,
        options TEXT[] NOT NULL CHECK (cardinality(options) = 4),
        answer SMALLINT NOT NULL CHECK (answer BETWEEN 0 AND 3),  -- zero-based index into options
        checksum TEXT NOT NULL, {_TS})""",
    f"""CREATE TABLE IF NOT EXISTS fill_in_the_blanks (
        id TEXT PRIMARY KEY,
        paragraph_id TEXT NOT NULL REFERENCES paragraphs(id) ON DELETE CASCADE,
        question TEXT NOT NULL, answer TEXT NOT NULL, checksum TEXT NOT NULL, {_TS})""",
    f"""CREATE TABLE IF NOT EXISTS match_the_columns (
        id TEXT PRIMARY KEY,
        paragraph_id TEXT NOT NULL REFERENCES paragraphs(id) ON DELETE CASCADE,
        column_a TEXT NOT NULL, column_b TEXT NOT NULL, checksum TEXT NOT NULL, {_TS})""",
    f"""CREATE TABLE IF NOT EXISTS true_false (
        id TEXT PRIMARY KEY,
        paragraph_id TEXT NOT NULL REFERENCES paragraphs(id) ON DELETE CASCADE,
        statement TEXT NOT NULL, answer BOOLEAN NOT NULL, checksum TEXT NOT NULL, {_TS})""",
    f"""CREATE TABLE IF NOT EXISTS short_answers (
        id TEXT PRIMARY KEY,
        paragraph_id TEXT NOT NULL REFERENCES paragraphs(id) ON DELETE CASCADE,
        question TEXT NOT NULL, answer TEXT NOT NULL,
        vector DOUBLE PRECISION[] NOT NULL, checksum TEXT NOT NULL, {_TS})""",
    f"""CREATE TABLE IF NOT EXISTS long_answers (
        id TEXT PRIMARY KEY,
        paragraph_id TEXT NOT NULL REFERENCES paragraphs(id) ON DELETE CASCADE,
        question TEXT NOT NULL, answer TEXT NOT NULL,
        vector DOUBLE PRECISION[] NOT NULL, checksum TEXT NOT NULL, {_TS})""",
    "CREATE INDEX IF NOT EXISTS idx_lessons_topic ON lessons(topic)",
    "CREATE INDEX IF NOT EXISTS idx_sections_lesson ON sections(lesson_id)",
    "CREATE INDEX IF NOT EXISTS idx_paragraphs_section ON paragraphs(section_id)",
    *[
        f"CREATE INDEX IF NOT EXISTS idx_{name}_paragraph ON {name}(paragraph_id)"
        for name in EXERCISE_COLUMNS
    ],
]
 
 
# ---------------------------------------------------------------------------
# JSON -> rows
# ---------------------------------------------------------------------------
 
def flatten(book: dict[str, Any]) -> dict[str, list[tuple]]:
    """Turn the nested book into one list of row tuples per table (column order = TABLES)."""
    rows: dict[str, list[tuple]] = {t.name: [] for t in TABLES}
    rows["topics"].append((book["topic"], book["name"], book["checksum"]))
 
    for lesson in book["lessons"]:
        rows["lessons"].append((lesson["id"], book["topic"], lesson["name"], lesson["checksum"]))
        for section in lesson["sections"]:
            rows["sections"].append(
                (section["id"], lesson["id"], section["name"], section["checksum"])
            )
            for paragraph in section["paragraphs"]:
                rows["paragraphs"].append(
                    (paragraph["id"], section["id"], paragraph["content"], paragraph["checksum"])
                )
                for table_name, columns in EXERCISE_COLUMNS.items():
                    for item in paragraph["exercises"][table_name]:
                        rows[table_name].append((
                            item["id"],
                            paragraph["id"],
                            *[item[c] for c in columns],
                            item["checksum"],
                        ))
    return rows
 
 
# ---------------------------------------------------------------------------
# Database helpers
# ---------------------------------------------------------------------------
 
def connection_params(args: argparse.Namespace) -> dict[str, Any]:
    return {
        "host": args.host,
        "port": args.port,
        "user": args.user,
        "password": args.password,
    }
 
 
def ensure_database(args: argparse.Namespace) -> None:
    """Create the target database if it does not exist yet."""
    with psycopg.connect(
        **connection_params(args), dbname=args.maintenance_db, autocommit=True
    ) as conn:
        exists = conn.execute(
            "SELECT 1 FROM pg_database WHERE datname = %s", (args.dbname,)
        ).fetchone()
        if exists:
            return
        try:
            conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(args.dbname)))
            print(f'Created database "{args.dbname}"')
        except psycopg.errors.DuplicateDatabase:
            pass  # created by someone else in the meantime
        except psycopg.errors.InsufficientPrivilege as exc:
            raise SystemExit(
                f'User "{args.user}" is not allowed to create databases: {exc}'
            ) from exc


def ensure_schema(args: argparse.Namespace) -> None:
    """Create the target schema and make it the default table namespace."""
    with psycopg.connect(**connection_params(args), dbname=args.dbname) as conn:
        with conn.cursor() as cur:
            cur.execute(
                sql.SQL("CREATE SCHEMA IF NOT EXISTS {}").format(
                    sql.Identifier(args.schema)
                )
            )
            cur.execute(
                sql.SQL("SET search_path TO {}").format(sql.Identifier(args.schema))
            )
 
 
def check_topic_conflicts(cur: psycopg.Cursor, book: dict[str, Any]) -> None:
    """Refuse to overwrite lessons that belong to a different topic (same id, e.g. T01-L01)."""
    lesson_ids = [lesson["id"] for lesson in book["lessons"]]
    cur.execute(
        "SELECT id, topic FROM lessons WHERE id = ANY(%s) AND topic <> %s",
        (lesson_ids, book["topic"]),
    )
    clashes = cur.fetchall()
    if clashes:
        listed = ", ".join(f'{lesson_id} (topic "{topic}")' for lesson_id, topic in clashes)
        raise SystemExit(
            f"Lesson ids already used by another topic: {listed}. "
            f'Regenerate this book with a different --topic-code (e.g. T02) and load it again.'
        )
 
 
def upsert_rows(
    cur: psycopg.Cursor, table: Table, rows: list[tuple]
) -> dict[str, int]:
    """Insert new rows; update a row only when its stored checksum differs."""
    query = sql.SQL(
        "INSERT INTO {table} ({columns}) VALUES ({values}) "
        "ON CONFLICT ({key}) DO UPDATE SET {updates}, updated_at = now() "
        "WHERE {table}.checksum IS DISTINCT FROM EXCLUDED.checksum "
        "RETURNING (xmax = 0) AS inserted"
    ).format(
        table=sql.Identifier(table.name),
        columns=sql.SQL(", ").join(map(sql.Identifier, table.columns)),
        values=sql.SQL(", ").join(sql.Placeholder() * len(table.columns)),
        key=sql.Identifier(table.key),
        updates=sql.SQL(", ").join(
            sql.SQL("{c} = EXCLUDED.{c}").format(c=sql.Identifier(c))
            for c in table.columns
            if c != table.key
        ),
    )
 
    counts = {"inserted": 0, "updated": 0, "unchanged": 0}
    for row in rows:
        cur.execute(query, row)
        result = cur.fetchone()  # None when the row exists and the checksum matched
        if result is None:
            counts["unchanged"] += 1
        elif result[0]:
            counts["inserted"] += 1
        else:
            counts["updated"] += 1
    return counts
 
 
def print_summary(stats: dict[str, dict[str, int]]) -> None:
    print(f'{"table":<22}{"inserted":>10}{"updated":>10}{"unchanged":>11}')
    totals: dict[str, int] = defaultdict(int)
    for table in TABLES:
        c = stats[table.name]
        print(f"{table.name:<22}{c['inserted']:>10}{c['updated']:>10}{c['unchanged']:>11}")
        for k, v in c.items():
            totals[k] += v
    print(f'{"total":<22}{totals["inserted"]:>10}{totals["updated"]:>10}{totals["unchanged"]:>11}')
 
 
# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
 
def main() -> None:
    cli = argparse.ArgumentParser(description="Load a generated textbook JSON into PostgreSQL.")
    cli.add_argument("json_file", help="Book JSON produced by main.py")
    cli.add_argument("--host", default=os.getenv("PGHOST", "localhost"))
    cli.add_argument("--port", type=int, default=int(os.getenv("PGPORT", "5432")))
    cli.add_argument("--user", default=os.getenv("PGUSER", "postgres"))
    cli.add_argument(
        "--password", default=os.getenv("PGPASSWORD"),
        help="Database password (prefer the PGPASSWORD environment variable)",
    )
    cli.add_argument("--dbname", default=os.getenv("PGDATABASE", "tenanta"))
    cli.add_argument(
        "--schema",
        default=os.getenv("PGSCHEMA", os.getenv("TENANT_1_ID", "tenanta")),
        help="Existing tenant schema to store the generated textbook tables in",
    )
    cli.add_argument(
        "--maintenance-db", default="postgres",
        help="Existing database used to create --dbname when it is missing",
    )
    cli.add_argument(
        "--recompute-checksums", action="store_true",
        help="Ignore checksums stored in the JSON and recompute all of them "
             "(use after editing the JSON by hand)",
    )
    cli.add_argument(
        "--dry-run", action="store_true",
        help="Validate the file and report row counts without touching the database",
    )
    args = cli.parse_args()
 
    with open(args.json_file, encoding="utf-8") as f:
        raw = json.load(f)
 
    try:
        book = BookRecord.model_validate(raw).model_dump()
    except ValidationError as exc:
        raise SystemExit(f"{args.json_file} does not match the expected schema:\n{exc}") from exc
 
    # Keep checksums found in the JSON; compute only the missing ones.
    add_checksums(book, recompute=args.recompute_checksums)
    rows = flatten(book)
 
    if args.dry_run:
        for table in TABLES:
            print(f"{table.name:<22}{len(rows[table.name]):>6} rows")
        return
 
    ensure_database(args)
    ensure_schema(args)
 
    stats: dict[str, dict[str, int]] = {}
    # One transaction: committed on success, rolled back if anything fails.
    with psycopg.connect(**connection_params(args), dbname=args.dbname) as conn:
        with conn.cursor() as cur:
            cur.execute(
                sql.SQL("SET search_path TO {}").format(sql.Identifier(args.schema))
            )
            for statement in DDL:
                cur.execute(statement)
            check_topic_conflicts(cur, book)
            for table in TABLES:
                stats[table.name] = upsert_rows(cur, table, rows[table.name])
 
    print_summary(stats)
 
 
if __name__ == "__main__":
    main()
 