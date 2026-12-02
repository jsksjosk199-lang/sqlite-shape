"""Create two synthetic databases for the quickstart."""

import sqlite3
from contextlib import closing
from pathlib import Path

BASE = """
CREATE TABLE inventory (sku TEXT PRIMARY KEY, stock INTEGER NOT NULL);
CREATE TABLE changes (sku TEXT NOT NULL);
INSERT INTO inventory VALUES ('001', 9);
"""

BEFORE = """
CREATE VIEW available_stock AS SELECT sku FROM inventory WHERE stock > 0;
CREATE TRIGGER track_count AFTER UPDATE OF stock ON inventory
BEGIN INSERT INTO changes VALUES (new.sku); END;
"""

AFTER = """
ALTER TABLE inventory ADD COLUMN archived INTEGER NOT NULL DEFAULT 0;
CREATE INDEX inventory_live ON inventory(stock) WHERE archived = 0;
CREATE VIEW available_stock AS SELECT sku FROM inventory WHERE stock > 0 AND archived = 0;
CREATE TRIGGER track_count AFTER UPDATE OF stock ON inventory WHEN new.archived = 0
BEGIN INSERT INTO changes VALUES (new.sku); END;
"""


def main():
    directory = Path("demo-data")
    directory.mkdir(exist_ok=False)
    for filename, sql in (("before.db", BEFORE), ("after.db", AFTER)):
        with closing(sqlite3.connect(directory / filename)) as connection:
            connection.executescript(BASE + sql)
    print(f"Created {directory / 'before.db'} and {directory / 'after.db'}")


if __name__ == "__main__":
    main()
