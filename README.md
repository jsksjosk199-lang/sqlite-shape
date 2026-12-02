# SQLite Shape

See what changed between two SQLite database schemas. SQLite Shape opens each snapshot in read-only mode and reports tables, columns, foreign keys, named indexes, views, and triggers. It reads SQLite schema metadata and skips application rows.

Requires Python 3.10 or newer with SQLite 3.37 or newer. Check SQLite with `python -c "import sqlite3; print(sqlite3.sqlite_version)"`. From the repository directory, create the demo databases in a fresh `demo-data` directory.

```sh
python examples/make_demo.py
python -m sqlite_shape demo-data/before.db demo-data/after.db
```

The demo reports a new column and index, a changed view, and a changed trigger.

```sh
python -m pip install .
sqlite-shape before.db after.db --format json --fail-on-change
```

- Ordinary table details include column type, declared `NOT NULL`, default SQL, primary-key position, generated-column status, foreign-key actions, and `STRICT` or `WITHOUT ROWID` flags.
- A change in stored DDL text counts as a definition change, including some whitespace and quoting changes. Use `--show-sql` to include the text in the report and inspect views, triggers, or named indexes closely.
- Objects are matched by kind and name. A renamed object appears as a removal and an addition. SQLite internal tables and indexes are excluded. Virtual tables are compared by stored DDL, with SQLite-reported shadow tables excluded.
- `--format json` emits `report_version: 1`. `--fail-on-change` returns `1` for a difference. Input errors return `2`.

For an actively updated database, use SQLite's backup API to create a consistent file. Read-only SQLite connections can require access to `-wal` and `-shm` files. Review schema output before sharing it, since column defaults and stored definitions may contain literal values.

Run the tests with `python -m unittest discover -s tests`.
