"""End-to-end deterministic CRM generation pipeline."""

from __future__ import annotations

import time
from pathlib import Path

import numpy as np
import pandas as pd
from faker import Faker

from synthetic_crm.config import SimulationConfig
from synthetic_crm.generators.accounts_contacts import generate_accounts_and_contacts
from synthetic_crm.generators.leads import generate_leads
from synthetic_crm.generators.lifecycle import simulate_crm_lifecycle
from synthetic_crm.generators.products import generate_products
from synthetic_crm.generators.quotes import generate_quotes_and_lines
from synthetic_crm.generators.users import generate_users
from synthetic_crm.storage.export import export_datasets
from synthetic_crm.utils.ids import SalesforceIdGenerator


def run_pipeline(cfg: SimulationConfig) -> tuple[dict[str, pd.DataFrame], Path, Path, float]:
    """Generate all 12 Salesforce objects, export to Parquet & DuckDB, return metadata."""
    t0 = time.perf_counter()

    rng = np.random.default_rng(cfg.seed)
    fake = Faker("en_US")
    Faker.seed(cfg.seed)
    fake.seed_instance(cfg.seed)
    id_gen = SalesforceIdGenerator()

    users_df = generate_users(cfg, rng, fake, id_gen)
    products_df = generate_products(id_gen)
    accounts_df, contacts_df = generate_accounts_and_contacts(cfg, users_df, rng, fake, id_gen)

    lifecycle = simulate_crm_lifecycle(
        cfg=cfg,
        users_df=users_df,
        products_df=products_df,
        accounts_df=accounts_df,
        contacts_df=contacts_df,
        rng=rng,
        id_gen=id_gen,
    )

    quotes_df, quote_lines_df, opps_df, olis_df = generate_quotes_and_lines(
        cfg=cfg,
        opportunities_df=lifecycle.opportunities_df,
        olis_df=lifecycle.olis_df,
        rng=rng,
        id_gen=id_gen,
    )

    leads_df = generate_leads(
        cfg=cfg,
        users_df=users_df,
        accounts_df=lifecycle.accounts_df,
        contacts_df=contacts_df,
        opportunities_df=opps_df,
        rng=rng,
        fake=fake,
        id_gen=id_gen,
    )

    tables: dict[str, pd.DataFrame] = {
        "users": users_df,
        "products": products_df,
        "accounts": lifecycle.accounts_df,
        "contacts": contacts_df,
        "leads": leads_df,
        "opportunities": opps_df,
        "opportunity_line_items": olis_df,
        "opportunity_line_item_history": lifecycle.oli_history_df,
        "quotes": quotes_df,
        "quote_lines": quote_lines_df,
        "contracts": lifecycle.contracts_df,
        "subscriptions": lifecycle.subscriptions_df,
    }

    parquet_dir, duckdb_path = export_datasets(cfg, tables)
    elapsed = time.perf_counter() - t0
    return tables, parquet_dir, duckdb_path, elapsed
