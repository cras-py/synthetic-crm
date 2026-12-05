"""Export generated DataFrames to Parquet (and optional CSV) and load into DuckDB."""

from __future__ import annotations

from pathlib import Path

import duckdb
import pandas as pd

from synthetic_crm.config import SimulationConfig

TABLE_ORDER = [
    "users",
    "products",
    "accounts",
    "contacts",
    "leads",
    "opportunities",
    "opportunity_line_items",
    "opportunity_line_item_history",
    "quotes",
    "quote_lines",
    "contracts",
    "subscriptions",
]


def export_datasets(
    cfg: SimulationConfig,
    tables: dict[str, pd.DataFrame],
) -> tuple[Path, Path]:
    """Write all 12 tables to Parquet files and build the DuckDB database with RevOps views."""
    parquet_dir = cfg.output.parquet_dir
    parquet_dir.mkdir(parents=True, exist_ok=True)

    duckdb_path = cfg.output.duckdb_path
    duckdb_path.parent.mkdir(parents=True, exist_ok=True)
    if duckdb_path.exists():
        duckdb_path.unlink()

    for name in TABLE_ORDER:
        df = tables[name]
        pq_path = parquet_dir / f"{name}.parquet"
        df.to_parquet(pq_path, index=False, engine="pyarrow", compression="snappy")
        if cfg.output.export_csv:
            df.to_csv(parquet_dir.parent / f"{name}.csv", index=False)

    con = duckdb.connect(str(duckdb_path))
    try:
        for name in TABLE_ORDER:
            pq_path = (parquet_dir / f"{name}.parquet").as_posix()
            con.execute(f"CREATE TABLE {name} AS SELECT * FROM read_parquet('{pq_path}')")

        views_sql = (Path(__file__).resolve().parent / "views.sql").read_text(encoding="utf-8")
        con.execute(views_sql)
    finally:
        con.close()

    return parquet_dir, duckdb_path
