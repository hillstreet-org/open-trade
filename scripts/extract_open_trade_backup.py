"""Extract Open Trade from a trusted, gzip-compressed plain pg_dump."""

import argparse
import gzip
import os
import re
from pathlib import Path

SECTION = re.compile(
    r"^--\n-- (?:Data for )?Name: (.*?); Type: (.*?); Schema: (.*?); Owner: .*\n--\n",
    re.MULTILINE,
)


def extract(source: Path, destination: Path) -> int:
    with gzip.open(source, "rt", encoding="utf-8") as backup:
        sql = backup.read()
    if "\n-- PostgreSQL database dump\n" not in sql[:4096]:
        raise ValueError("Expected a plain PostgreSQL pg_dump")

    sections = list(SECTION.finditer(sql))
    selected = []
    has_schema = False
    has_revision = False
    for index, section in enumerate(sections):
        name, kind, schema = section.groups()
        is_schema = (name, kind, schema) == ("open_trade", "SCHEMA", "-")
        if not (schema == "open_trade" or is_schema):
            continue
        has_schema |= is_schema
        has_revision |= (name, kind, schema) == ("alembic_version", "TABLE DATA", "open_trade")
        end = sections[index + 1].start() if index + 1 < len(sections) else len(sql)
        selected.append(sql[section.start():end])

    if not has_schema or not has_revision:
        raise ValueError("Backup is missing the Open Trade schema or migration revision")

    descriptor = os.open(destination, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as output:
        output.write("SET check_function_bodies = false;\nSET client_encoding = 'UTF8';\n")
        output.writelines(selected)
    return len(selected)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("backup", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    print(f"Extracted {extract(args.backup, args.output)} Open Trade objects.")
