"""Small, additive schema upgrade run at startup.

`Base.metadata.create_all` creates missing tables but never adds columns to tables that already exist.
Phases 6 to 8 add columns to existing tables, so this adds only the missing ones. It never drops, renames or
rewrites anything, so existing records and reviewer decisions are untouched.
"""
import logging

from sqlalchemy import inspect, text

from .database import Base, engine

logger = logging.getLogger("egf.migrate")


def _ddl_type(column) -> str:
    return column.type.compile(dialect=engine.dialect)


def add_missing_columns() -> list[str]:
    added = []
    insp = inspect(engine)
    for table in Base.metadata.sorted_tables:
        if not insp.has_table(table.name):
            continue
        existing = {c["name"] for c in insp.get_columns(table.name)}
        for column in table.columns:
            if column.name in existing:
                continue
            default = ""
            if column.default is not None and getattr(column.default, "is_scalar", False):
                value = column.default.arg
                if isinstance(value, bool):
                    default = " DEFAULT " + ("TRUE" if value else "FALSE")
                elif isinstance(value, (int, float)):
                    default = f" DEFAULT {value}"
                elif isinstance(value, str):
                    default = " DEFAULT '" + value.replace("'", "''") + "'"
            ddl = f'ALTER TABLE "{table.name}" ADD COLUMN "{column.name}" {_ddl_type(column)}{default}'
            with engine.begin() as conn:
                conn.execute(text(ddl))
            if column.index:
                with engine.begin() as conn:
                    conn.execute(text(f'CREATE INDEX IF NOT EXISTS "ix_{table.name}_{column.name}" '
                                      f'ON "{table.name}" ("{column.name}")'))
            added.append(f"{table.name}.{column.name}")
            logger.info("Added column %s.%s", table.name, column.name)
    return added
