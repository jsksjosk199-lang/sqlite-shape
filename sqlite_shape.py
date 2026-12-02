"""Explain the schema changes between two SQLite databases."""

import argparse
import json
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

VERSION = "0.1.0"
MIN_SQLITE = (3, 37, 0)
COLUMN_KINDS = {0: "ordinary", 1: "hidden", 2: "virtual generated", 3: "stored generated"}


def get_columns(connection, name):
    columns = {}
    rows = connection.execute(
        'SELECT name, type, "notnull", dflt_value, pk, hidden FROM pragma_table_xinfo(?, \'main\') ORDER BY cid',
        (name,),
    )
    for column, declared_type, not_null, default, pk, hidden in rows:
        columns[column] = {
            "declared_type": declared_type,
            "declared_not_null": bool(not_null),
            "default_sql": default,
            "primary_key_position": pk,
            "kind": COLUMN_KINDS.get(hidden, f"SQLite flag {hidden}"),
        }
    return columns


def get_foreign_keys(connection, name):
    keys = {}
    rows = connection.execute(
        '''SELECT id, "table", "from", "to", on_update, on_delete, match
           FROM pragma_foreign_key_list(?, 'main') ORDER BY id, seq''',
        (name,),
    )
    for key_id, parent, source, target, on_update, on_delete, match in rows:
        if key_id not in keys:
            keys[key_id] = {
                "table": parent,
                "columns": [],
                "on_update": on_update,
                "on_delete": on_delete,
                "match": match,
            }
        keys[key_id]["columns"].append({"from": source, "to": target})
    return sorted(keys.values(), key=json.dumps)


def get_schema(path):
    location = path.resolve(strict=True)
    if not location.is_file():
        raise ValueError("expected a regular SQLite database file")
    uri = location.as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as connection:
        connection.execute("PRAGMA query_only = ON")
        connection.execute("PRAGMA trusted_schema = OFF")
        connection.execute("BEGIN")
        tables = {
            name: (kind, bool(without_rowid), bool(strict))
            for name, kind, without_rowid, strict in connection.execute(
                "SELECT name, type, wr, strict FROM pragma_table_list WHERE schema = 'main'"
            )
        }
        objects = {}
        rows = connection.execute(
            "SELECT type, name, tbl_name, sql FROM main.sqlite_schema WHERE sql IS NOT NULL"
        )
        for object_type, name, owner, sql in rows:
            if name.lower().startswith("sqlite_") or tables.get(owner, (None,))[0] == "shadow":
                continue
            definition = {"table": owner, "sql": sql}
            if object_type == "table":
                kind, without_rowid, strict = tables[name]
                definition.update(kind=kind, without_rowid=without_rowid, strict=strict)
                if kind == "table":
                    definition["columns"] = get_columns(connection, name)
                    definition["foreign_keys"] = get_foreign_keys(connection, name)
            objects[(object_type, name)] = definition
        return objects


def differences(before, after):
    return {
        key: {"before": before.get(key), "after": after.get(key)}
        for key in sorted(before.keys() | after.keys())
        if before.get(key) != after.get(key)
    }


def object_changes(before, after, show_sql):
    old = {key: value for key, value in before.items() if key not in ("sql", "columns")}
    new = {key: value for key, value in after.items() if key not in ("sql", "columns")}
    changes = differences(old, new)
    old_columns, new_columns = before.get("columns", {}), after.get("columns", {})
    columns = differences(old_columns, new_columns)
    if columns:
        changes["columns"] = columns
    common = old_columns.keys() & new_columns.keys()
    old_order = [name for name in old_columns if name in common]
    new_order = [name for name in new_columns if name in common]
    if old_order != new_order:
        changes["column_order"] = {"before": old_order, "after": new_order}
    if before["sql"] != after["sql"]:
        changes["definition_changed"] = True
        if show_sql:
            changes["sql"] = {"before": before["sql"], "after": after["sql"]}
    return changes


def compare(before, after, show_sql):
    changes = []
    for key in sorted(before.keys() | after.keys()):
        object_type, name = key
        if key in before and key in after:
            details = object_changes(before[key], after[key], show_sql)
            if details:
                changes.append({"type": object_type, "name": name, "status": "changed", "changes": details})
        else:
            added = key in after
            definition = (after if added else before)[key]
            detail = {name: value for name, value in definition.items() if name != "sql" or show_sql}
            changes.append({"type": object_type, "name": name, "status": "added" if added else "removed", "object": detail})

    counts = {status: sum(change["status"] == status for change in changes) for status in ("added", "removed", "changed")}
    return {"report_version": 1, "counts": counts, "objects": changes}


def as_text(report):
    counts = report["counts"]
    lines = [f"SQLite schema: {counts['added']} added, {counts['removed']} removed, {counts['changed']} changed"]
    for obj in report["objects"]:
        lines.append(f"\n{obj['status'].upper()} {obj['type']} {json.dumps(obj['name'])}")
        if "object" in obj and "sql" in obj["object"]:
            lines.append(f"  definition: {json.dumps(obj['object']['sql'])}")
        for name, values in obj.get("changes", {}).items():
            if name == "columns":
                for column, pair in values.items():
                    status = "added" if pair["before"] is None else "removed" if pair["after"] is None else "changed"
                    lines.append(f"  column {json.dumps(column)} {status}")
                    for field, value in differences(pair["before"] or {}, pair["after"] or {}).items():
                        lines.append(f"    {field}: {json.dumps(value['before'])} -> {json.dumps(value['after'])}")
            elif name == "definition_changed":
                lines.append("  stored SQL definition changed")
            else:
                lines.append(f"  {name}: {json.dumps(values['before'])} -> {json.dumps(values['after'])}")
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("before", type=Path, help="original SQLite database")
    parser.add_argument("after", type=Path, help="new SQLite database")
    parser.add_argument("--format", choices=("text", "json"), default="text")
    parser.add_argument("--show-sql", action="store_true", help="include stored SQL definitions")
    parser.add_argument("--fail-on-change", action="store_true", help="exit 1 when the schemas differ")
    parser.add_argument("--version", action="version", version=f"sqlite-shape {VERSION}")
    args = parser.parse_args(argv)
    if sqlite3.sqlite_version_info < MIN_SQLITE:
        parser.error(f"SQLite 3.37 or newer is required (found {sqlite3.sqlite_version})")

    schemas = []
    for path in (args.before, args.after):
        try:
            schemas.append(get_schema(path))
        except (OSError, RuntimeError, sqlite3.Error, ValueError) as error:
            print(f"sqlite-shape: {path}: {error}", file=sys.stderr)
            return 2
    report = compare(*schemas, args.show_sql)
    print(json.dumps(report, indent=2) if args.format == "json" else as_text(report))
    return int(args.fail_on_change and bool(report["objects"]))


if __name__ == "__main__":
    raise SystemExit(main())
