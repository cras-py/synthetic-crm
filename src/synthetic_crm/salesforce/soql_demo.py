"""Interactive simple-salesforce SOQL showcase against a loaded Developer Edition org.

Every core query uses 100% standard Salesforce fields so it works immediately on a
brand-new Developer Edition org. If the optional SFDX RevOps custom fields are deployed,
bonus ARR / Segment / Push-Count SOQL queries run automatically as well.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import pandas as pd
from rich.console import Console
from rich.panel import Panel
from rich.syntax import Syntax
from rich.table import Table


@dataclass(frozen=True)
class DemoQuery:
    key: str
    title: str
    concept: str
    soql: str
    requires_custom_fields: bool = False


STANDARD_DEMO_QUERIES: list[DemoQuery] = [
    DemoQuery(
        key="top_open_opps",
        title="1. Top 10 Open Pipeline Opportunities",
        concept="Basic SELECT, WHERE, ORDER BY, LIMIT + parent lookup (Account.Name)",
        soql=(
            "SELECT Name, Account.Name, Type, StageName, Amount, Probability, CloseDate, NextStep\n"
            "FROM Opportunity\n"
            "WHERE IsClosed = false\n"
            "ORDER BY Amount DESC NULLS LAST\n"
            "LIMIT 10"
        ),
    ),
    DemoQuery(
        key="pipeline_by_stage",
        title="2. Open Pipeline Funnel by Stage",
        concept="SOQL Aggregate Query (GROUP BY, COUNT, SUM, AVG)",
        soql=(
            "SELECT StageName, COUNT(Id) dealCount, SUM(Amount) totalTcv, AVG(Probability) avgProb\n"
            "FROM Opportunity\n"
            "WHERE IsClosed = false\n"
            "GROUP BY StageName\n"
            "ORDER BY AVG(Probability) ASC"
        ),
    ),
    DemoQuery(
        key="bookings_by_type",
        title="3. Closed Deals & Win Breakdown by Opportunity Type",
        concept="Multi-column GROUP BY (Type, IsWon) for Win Rate & ASP inputs",
        soql=(
            "SELECT Type, IsWon, COUNT(Id) deals, SUM(Amount) totalTcv, AVG(Amount) avgDeal\n"
            "FROM Opportunity\n"
            "WHERE IsClosed = true\n"
            "GROUP BY Type, IsWon\n"
            "ORDER BY Type, IsWon DESC"
        ),
    ),
    DemoQuery(
        key="oli_traversal",
        title="4. Top Product Line Items (Multi-hop Child-to-Parent Traversal)",
        concept="Dot-notation traversal across 3 objects: OpportunityLineItem -> Opportunity -> Account & Product2",
        soql=(
            "SELECT Opportunity.Account.Name, Opportunity.Name, Product2.ProductCode, "
            "Product2.Name, Quantity, UnitPrice, TotalPrice\n"
            "FROM OpportunityLineItem\n"
            "WHERE Opportunity.IsWon = true\n"
            "ORDER BY TotalPrice DESC\n"
            "LIMIT 10"
        ),
    ),
    DemoQuery(
        key="account_subqueries",
        title="5. Accounts with Nested Contacts & Open Opportunities",
        concept="Parent-to-Child Relationship Subqueries in a single SOQL call",
        soql=(
            "SELECT Name, BillingState, AnnualRevenue,\n"
            "       (SELECT Name, Title, Email FROM Contacts LIMIT 3),\n"
            "       (SELECT Name, StageName, Amount, CloseDate FROM Opportunities WHERE IsClosed = false LIMIT 3)\n"
            "FROM Account\n"
            "WHERE Id IN (SELECT AccountId FROM Opportunity WHERE IsClosed = false)\n"
            "ORDER BY AnnualRevenue DESC NULLS LAST\n"
            "LIMIT 5"
        ),
    ),
    DemoQuery(
        key="franchise_hierarchy",
        title="6. Franchise Parent-Child Account Hierarchy",
        concept="Self-referencing lookup traversal (Account.Parent.Name)",
        soql=(
            "SELECT Name, Parent.Name, BillingCity, BillingState, NumberOfEmployees, AnnualRevenue\n"
            "FROM Account\n"
            "WHERE ParentId != null\n"
            "ORDER BY Parent.Name, Name\n"
            "LIMIT 10"
        ),
    ),
    DemoQuery(
        key="hygiene_audit",
        title="7. Open Pipeline CRM Hygiene Audit",
        concept="Date literals (TODAY) + NULL checks to spot stale or past-due pipeline",
        soql=(
            "SELECT Name, Account.Name, StageName, Amount, CloseDate, NextStep\n"
            "FROM Opportunity\n"
            "WHERE IsClosed = false AND (CloseDate < TODAY OR NextStep = null)\n"
            "ORDER BY CloseDate ASC\n"
            "LIMIT 10"
        ),
    ),
]

CUSTOM_FIELD_DEMO_QUERIES: list[DemoQuery] = [
    DemoQuery(
        key="arr_by_segment",
        title="8. [Custom Fields] Closed-Won ARR Breakdown by Segment",
        concept="Aggregate SOQL over deployed RevOps ARR fields (New/Expansion/Renewal ARR)",
        soql=(
            "SELECT Segment__c, COUNT(Id) wonDeals, SUM(New_ARR__c) newArr,\n"
            "       SUM(Expansion_ARR__c) expArr, SUM(Renewal_ARR__c) renArr, SUM(Total_ARR__c) totalArr\n"
            "FROM Opportunity\n"
            "WHERE IsWon = true AND Segment__c != null\n"
            "GROUP BY Segment__c\n"
            "ORDER BY SUM(Total_ARR__c) DESC"
        ),
        requires_custom_fields=True,
    ),
    DemoQuery(
        key="hygiene_pushes",
        title="9. [Custom Fields] High Push-Count Open Deals",
        concept="Filtering custom numeric hygiene metric (Push_Count__c >= 3)",
        soql=(
            "SELECT Name, Account.Name, Segment__c, StageName, Total_ARR__c, Push_Count__c, CloseDate\n"
            "FROM Opportunity\n"
            "WHERE IsClosed = false AND Push_Count__c >= 3\n"
            "ORDER BY Push_Count__c DESC, Total_ARR__c DESC\n"
            "LIMIT 10"
        ),
        requires_custom_fields=True,
    ),
]


def flatten_soql_records(records: list[dict[str, Any]]) -> pd.DataFrame:
    """Flatten nested simple-salesforce SOQL records (including dot lookups & subqueries) into a DataFrame."""
    flat_rows: list[dict[str, Any]] = []
    for rec in records:
        row: dict[str, Any] = {}
        for k, v in rec.items():
            if k == "attributes":
                continue
            if isinstance(v, dict):
                # Subquery result dict has 'totalSize' and 'records'
                if "records" in v and "totalSize" in v:
                    sub_recs = v.get("records", [])
                    names = [
                        str(sr.get("Name") or sr.get("Id") or "")
                        for sr in sub_recs
                    ]
                    joined = "; ".join(n for n in names if n)
                    row[k] = f"({v['totalSize']}) {joined}" if joined else f"({v['totalSize']})"
                else:
                    # Parent lookup object (possibly nested 2+ levels like Opportunity.Account.Name)
                    nested = _flatten_dict(v, prefix=k)
                    row.update(nested)
            else:
                row[k] = v
        flat_rows.append(row)
    return pd.DataFrame(flat_rows)


def _flatten_dict(d: dict[str, Any], prefix: str) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in d.items():
        if k == "attributes":
            continue
        col = f"{prefix}.{k}"
        if isinstance(v, dict):
            out.update(_flatten_dict(v, prefix=col))
        else:
            out[col] = v
    return out


def _format_cell(val: Any) -> str:
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return "-"
    if isinstance(val, float):
        if abs(val) >= 1000:
            return f"{val:,.2f}"
        return f"{val:.2f}"
    return str(val)


def _has_custom_opp_fields(sf: Any) -> bool:
    try:
        desc = sf.Opportunity.describe()
        names = {f["name"] for f in desc.get("fields", [])}
        return {"Segment__c", "Total_ARR__c", "Push_Count__c"}.issubset(names)
    except Exception:
        return False


def run_soql_demo(
    sf: Any,
    query_keys: list[str] | None = None,
    console: Console | None = None,
) -> dict[str, pd.DataFrame]:
    """Run the curated simple-salesforce SOQL showcase and print results."""
    console = console or Console()

    queries = list(STANDARD_DEMO_QUERIES)
    if _has_custom_opp_fields(sf):
        queries.extend(CUSTOM_FIELD_DEMO_QUERIES)

    if query_keys:
        wanted = set(query_keys)
        queries = [q for q in queries if q.key in wanted]

    outputs: dict[str, pd.DataFrame] = {}
    for dq in queries:
        console.print()
        console.print(
            Panel(
                Syntax(dq.soql, "sql", theme="monokai", word_wrap=True),
                title=f"[bold cyan]{dq.title}[/bold cyan]",
                subtitle=f"[dim]{dq.concept}[/dim]",
                expand=False,
            )
        )
        res = sf.query_all(dq.soql.replace("\n", " "))
        recs = res.get("records", [])
        df = flatten_soql_records(recs)
        outputs[dq.key] = df

        if df.empty:
            console.print("[yellow]  (0 rows returned)[/yellow]")
            continue

        tbl = Table(show_lines=False)
        for col in df.columns:
            justify = "right" if pd.api.types.is_numeric_dtype(df[col]) else "left"
            tbl.add_column(str(col), justify=justify, overflow="fold")
        for _, r in df.iterrows():
            tbl.add_row(*[_format_cell(r[c]) for c in df.columns])
        console.print(tbl)
        console.print(f"[dim]Returned {len(df)} row(s) via sf.query_all()[/dim]")

    return outputs
