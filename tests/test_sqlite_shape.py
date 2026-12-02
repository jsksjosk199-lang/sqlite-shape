import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path


class SQLiteShapeTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.before = Path(directory.name) / "before #.db"
        self.after = Path(directory.name) / "after.db"

    def build(self, path, sql):
        with closing(sqlite3.connect(path)) as connection:
            connection.executescript(sql)

    def run_cli(self, *args):
        return subprocess.run(
            [sys.executable, "-m", "sqlite_shape", str(self.before), str(self.after), *args],
            capture_output=True,
            text=True,
            check=False,
        )

    def test_schema_changes_and_input_files_remain_identical(self):
        shared = 'CREATE TABLE parent(p1 TEXT, p2 INTEGER, PRIMARY KEY(p1,p2)); CREATE TABLE audit(id);'
        self.build(self.before, shared + '''
            CREATE TABLE "odd name"(a TEXT, b INTEGER, FOREIGN KEY(a,b) REFERENCES parent(p1,p2));
            CREATE VIEW current_listing AS SELECT a FROM "odd name";
            CREATE TRIGGER audit_write AFTER INSERT ON "odd name" BEGIN INSERT INTO audit VALUES (new.b); END;
        ''')
        self.build(self.after, shared + '''
            CREATE TABLE "odd name"(b INTEGER, a TEXT NOT NULL, c TEXT GENERATED ALWAYS AS (a || '!' ),
                FOREIGN KEY(a,b) REFERENCES parent(p1,p2) ON DELETE CASCADE) STRICT;
            CREATE INDEX named_index ON "odd name"(b);
            CREATE VIEW current_listing AS SELECT c FROM "odd name";
            CREATE TRIGGER audit_write AFTER INSERT ON "odd name" BEGIN INSERT INTO audit VALUES (new.c); END;
        ''')
        originals = (self.before.read_bytes(), self.after.read_bytes())
        result = self.run_cli("--format", "json", "--fail-on-change")
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual((self.before.read_bytes(), self.after.read_bytes()), originals)
        report = json.loads(result.stdout)
        self.assertEqual(report["counts"], {"added": 1, "removed": 0, "changed": 3})
        by_type = {item["type"]: item for item in report["objects"]}
        change = by_type["table"]["changes"]
        self.assertEqual(change["column_order"], {"before": ["a", "b"], "after": ["b", "a"]})
        self.assertEqual(change["columns"]["c"]["after"]["kind"], "virtual generated")
        self.assertEqual(change["foreign_keys"]["after"][0]["on_delete"], "CASCADE")
        self.assertEqual(change["strict"], {"before": False, "after": True})
        self.assertNotIn("sql", by_type["view"]["changes"])
        self.assertTrue(by_type["trigger"]["changes"]["definition_changed"])

    def test_row_only_changes_are_ignored(self):
        self.build(self.before, "CREATE TABLE samples(value); INSERT INTO samples VALUES (12345);")
        self.build(self.after, "CREATE TABLE samples(value); INSERT INTO samples VALUES (67890);")
        result = self.run_cli("--format", "json", "--fail-on-change")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["objects"], [])

    def test_stored_sql_is_optional_in_both_modes(self):
        self.build(self.before, "CREATE VIEW demo AS SELECT 'old marker';")
        self.build(self.after, "CREATE VIEW demo AS SELECT 'new marker';")
        normal = self.run_cli()
        full = self.run_cli("--show-sql")
        self.assertNotIn("old marker", normal.stdout)
        self.assertIn("old marker", full.stdout)
        self.assertIn("new marker", full.stdout)

    def test_missing_and_non_database_inputs_fail_without_creating_files(self):
        self.build(self.after, "CREATE TABLE samples(value);")
        result = self.run_cli()
        self.assertEqual(result.returncode, 2)
        self.assertFalse(self.before.exists())
        self.before.write_text("this is not sqlite", encoding="utf-8")
        result = self.run_cli()
        self.assertEqual(result.returncode, 2)
        self.assertIn("file is not a database", result.stderr)

    def test_virtual_table_shadows_are_omitted(self):
        self.build(self.before, "CREATE TABLE baseline(id);")
        try:
            self.build(self.after, "CREATE TABLE baseline(id); CREATE VIRTUAL TABLE words USING fts5(body);")
        except sqlite3.OperationalError as error:
            self.skipTest(str(error))
        result = self.run_cli("--format", "json")
        self.assertEqual(result.returncode, 0, result.stderr)
        objects = json.loads(result.stdout)["objects"]
        self.assertEqual([(entry["name"], entry["status"]) for entry in objects], [("words", "added")])
