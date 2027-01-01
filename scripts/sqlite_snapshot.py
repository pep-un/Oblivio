"""Create a checked SQLite backup or restore it to a new file, without Django."""

import argparse
import os
import sqlite3
from contextlib import closing
from pathlib import Path


def snapshot_database(source: Path, destination: Path) -> None:
    """Copy an initialized Django database, never overwriting an existing file."""
    source = source.resolve(strict=True)
    if not source.is_file() or source.stat().st_size == 0:
        raise ValueError("Source must be a non-empty database file.")

    destination = destination.absolute()
    if any(os.path.lexists(f"{destination}{suffix}") for suffix in ("-wal", "-shm", "-journal")):
        raise FileExistsError("Destination has existing SQLite sidecar files.")
    created = verified = False
    try:
        # A read-only URI also prevents accidentally creating a missing source.
        with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as origin:
            if origin.execute(
                "SELECT 1 FROM sqlite_schema WHERE type='table' AND name='django_migrations'"
            ).fetchone() is None:
                raise ValueError("Source is not an initialized Django database.")

            # Exclusive creation protects existing databases and symlinks.
            fd = os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            created = True
            os.close(fd)
            with closing(sqlite3.connect(destination)) as copy:
                origin.backup(copy)
                if copy.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                    raise ValueError("Snapshot integrity check failed.")
                if copy.execute("PRAGMA foreign_key_check").fetchone() is not None:
                    raise ValueError("Snapshot foreign key check failed.")
        verified = True
    finally:
        if created and not verified:
            destination.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    try:
        snapshot_database(args.source, args.destination)
    except FileExistsError:
        parser.exit(1, "Destination already exists. Choose a new file.\n")
    except (OSError, sqlite3.Error, ValueError):
        # Do not print raw database contents, private filenames or SQLite diagnostics.
        parser.exit(1, "Snapshot failed. Check the source database, destination and permissions.\n")
    print("Snapshot created; SQLite integrity and foreign key checks passed.")


if __name__ == "__main__":
    main()
