"""Tests for the Salesforce Developer Edition slicer, CSV exporter, loader, cleanup, and SOQL demo."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

import pytest
from rich.console import Console

from synthetic_crm.salesforce.loader import (
    SalesforceLoader,
    clean_salesforce_load,
)
from synthetic_crm.salesforce.slicer import (
    STANDARD_LEAD_STATUS_MAP,
    STANDARD_STAGE_MAP,
    export_salesforce_csvs,
    slice_for_salesforce,
)
from synthetic_crm.salesforce.soql_demo import flatten_soql_records, run_soql_demo

DB_PATH = Path(__file__).resolve().parents[1] / "data" / "synthetic_crm.duckdb"


class _FakeSObject:
    def __init__(self, fields: list[dict[str, Any]]) -> None:
        self._fields = fields

    def describe(self) -> dict[str, Any]:
        return {"fields": self._fields}


class FakeSalesforce:
    """In-memory mock of simple_salesforce.Salesforce supporting limits, describe, query, and composite."""

    def __init__(
        self,
        storage_remaining_mb: float = 4.8,
        storage_max_mb: float = 5.0,
        include_custom_fields: bool = False,
        audit_fields_createable: bool = False,
    ) -> None:
        self.sf_instance = "mock-dev.develop.my.salesforce.com"
        self.storage_remaining_mb = storage_remaining_mb
        self.storage_max_mb = storage_max_mb
        self.include_custom_fields = include_custom_fields
        self.audit_fields_createable = audit_fields_createable

        self._id_counter = 1000
        self.store: dict[str, dict[str, dict[str, Any]]] = {
            "Product2": {},
            "PricebookEntry": {},
            "Account": {},
            "Contact": {},
            "Lead": {},
            "Opportunity": {},
            "OpportunityLineItem": {},
            "Contract": {},
        }
        self.deleted_order: list[str] = []

        # Standard createable fields per object
        std_fields: dict[str, list[str]] = {
            "Product2": ["Name", "ProductCode", "Family", "IsActive", "Description"],
            "PricebookEntry": ["Pricebook2Id", "Product2Id", "UnitPrice", "IsActive", "UseStandardPrice"],
            "Account": [
                "Name", "Type", "Industry", "BillingCity", "BillingState", "BillingCountry",
                "Website", "NumberOfEmployees", "AnnualRevenue", "Description", "ParentId",
            ],
            "Contact": ["AccountId", "FirstName", "LastName", "Email", "Phone", "Title", "Description"],
            "Lead": [
                "FirstName", "LastName", "Email", "Company", "Title", "State",
                "Country", "Industry", "LeadSource", "Status", "Description",
            ],
            "Opportunity": [
                "AccountId", "Name", "Type", "StageName", "CloseDate", "Amount",
                "Probability", "LeadSource", "NextStep", "Pricebook2Id", "Description",
            ],
            "OpportunityLineItem": ["OpportunityId", "PricebookEntryId", "Quantity", "TotalPrice", "Description"],
            "Contract": ["AccountId", "StartDate", "ContractTerm", "Status", "Description"],
        }
        custom_fields: dict[str, list[str]] = {
            "Product2": ["Synthetic_Id__c", "Product_Pillar__c", "Revenue_Type__c", "Is_Recurring__c"],
            "PricebookEntry": [],
            "Account": ["Synthetic_Id__c", "Segment__c", "Cuisine_Type__c", "Location_Count__c"],
            "Contact": ["Synthetic_Id__c", "Buying_Role__c", "Is_Primary_Contact__c"],
            "Lead": ["Synthetic_Id__c", "Segment__c", "Synthetic_Status__c"],
            "Opportunity": [
                "Synthetic_Id__c", "Segment__c", "New_ARR__c", "Expansion_ARR__c",
                "Renewal_ARR__c", "Total_ARR__c", "Push_Count__c",
            ],
            "OpportunityLineItem": ["Synthetic_Id__c", "Total_ARR__c", "Term_Months__c"],
            "Contract": ["Synthetic_Id__c", "Contract_ARR__c", "Auto_Renew__c"],
        }

        for obj, flist in std_fields.items():
            meta_list: list[dict[str, Any]] = [
                {"name": fn, "createable": True, "type": "string", "restrictedPicklist": False}
                for fn in flist
            ]
            meta_list.append(
                {
                    "name": "CreatedDate",
                    "createable": audit_fields_createable,
                    "type": "datetime",
                    "restrictedPicklist": False,
                }
            )
            if include_custom_fields:
                for cf in custom_fields.get(obj, []):
                    meta_list.append(
                        {"name": cf, "createable": True, "type": "string", "restrictedPicklist": False}
                    )
            setattr(self, obj, _FakeSObject(meta_list))

    def limits(self) -> dict[str, Any]:
        return {
            "DataStorageMB": {"Max": self.storage_max_mb, "Remaining": self.storage_remaining_mb},
            "DailyApiRequests": {"Max": 15000, "Remaining": 14950},
        }

    def query(self, soql: str) -> dict[str, Any]:
        if "FROM Pricebook2" in soql:
            return {"totalSize": 1, "done": True, "records": [{"Id": "01s000000000001AAA"}]}
        return self.query_all(soql)

    def query_all(self, soql: str) -> dict[str, Any]:
        if "FROM Product2" in soql:
            return {
                "totalSize": len(self.store["Product2"]),
                "done": True,
                "records": [
                    {"Id": rid, "ProductCode": r.get("ProductCode")}
                    for rid, r in self.store["Product2"].items()
                ],
            }
        if "FROM PricebookEntry" in soql:
            return {
                "totalSize": len(self.store["PricebookEntry"]),
                "done": True,
                "records": [
                    {"Id": rid, "Product2Id": r.get("Product2Id")}
                    for rid, r in self.store["PricebookEntry"].items()
                ],
            }
        # Generic mock response for SOQL demo queries
        if "GROUP BY StageName" in soql:
            return {
                "totalSize": 2,
                "done": True,
                "records": [
                    {"StageName": "Prospecting", "dealCount": 5, "totalTcv": 125000.0, "avgProb": 10.0},
                    {"StageName": "Negotiation/Review", "dealCount": 3, "totalTcv": 280000.0, "avgProb": 85.0},
                ],
            }
        if "FROM Account" in soql and "(SELECT" in soql:
            return {
                "totalSize": 1,
                "done": True,
                "records": [
                    {
                        "attributes": {"type": "Account"},
                        "Name": "TableStack Bistro",
                        "BillingState": "TX",
                        "AnnualRevenue": 4500000.0,
                        "Contacts": {
                            "totalSize": 1,
                            "records": [{"attributes": {"type": "Contact"}, "Name": "Jane Owner"}],
                        },
                        "Opportunities": {
                            "totalSize": 1,
                            "records": [{"attributes": {"type": "Opportunity"}, "Name": "TableStack Bistro - Expansion"}],
                        },
                    }
                ],
            }
        return {
            "totalSize": 1,
            "done": True,
            "records": [
                {
                    "attributes": {"type": "Opportunity"},
                    "Name": "Demo Opp",
                    "Account": {"attributes": {"type": "Account"}, "Name": "TableStack Bistro"},
                    "Amount": 50000.0,
                }
            ],
        }

    def restful(self, path: str, method: str = "GET", json: dict[str, Any] | None = None) -> Any:
        if path.startswith("composite/sobjects") and method == "POST":
            assert json is not None
            records = json["records"]
            assert len(records) <= 200
            out = []
            for rec in records:
                obj = rec["attributes"]["type"]
                self._id_counter += 1
                sf_id = f"{obj[:3].upper()}{self._id_counter:015d}"
                saved = {k: v for k, v in rec.items() if k != "attributes"}
                saved["Id"] = sf_id
                self.store[obj][sf_id] = saved
                out.append({"id": sf_id, "success": True, "errors": []})
            return out

        if path.startswith("composite/sobjects") and method == "PATCH":
            assert json is not None
            out = []
            for rec in json["records"]:
                obj = rec["attributes"]["type"]
                sf_id = rec["id"]
                assert sf_id in self.store[obj]
                for k, v in rec.items():
                    if k not in ("attributes", "id"):
                        self.store[obj][sf_id][k] = v
                out.append({"id": sf_id, "success": True, "errors": []})
            return out

        if path.startswith("composite/sobjects") and method == "DELETE":
            qs = parse_qs(urlparse(path).query)
            ids = qs["ids"][0].split(",")
            out = []
            for sf_id in ids:
                found_obj = None
                for obj, bucket in self.store.items():
                    if sf_id in bucket:
                        del bucket[sf_id]
                        found_obj = obj
                        break
                assert found_obj is not None, f"Tried to delete unknown id {sf_id}"
                if not self.deleted_order or self.deleted_order[-1] != found_obj:
                    self.deleted_order.append(found_obj)
                out.append({"id": sf_id, "success": True, "errors": []})
            return out

        raise NotImplementedError(f"Unsupported mock restful call: {method} {path}")


def test_dev_edition_slice_respects_5mb_limit_and_referential_integrity() -> None:
    sl = slice_for_salesforce(DB_PATH, profile_name="dev-edition", seed=42)

    # Strictly within Dev Edition 5 MB budget (capped at 2,000 rows / ~3.9 MB)
    assert 500 <= sl.total_records <= 2000
    assert sl.estimated_storage_mb <= 4.0

    # Stratified coverage & franchise hierarchies present
    assert set(sl.summary["account_segments"].keys()) == {"Enterprise", "Mid-Market", "SMB"}
    assert sl.summary["child_franchise_accounts"] > 0
    assert sl.summary["open_opportunities"] > 0
    assert sl.summary["closed_won_opportunities"] > 0

    # 100% referential integrity within the slice
    prod_ids = set(sl.tables["Product2"]["Synthetic_Id__c"])
    pbe_prod_ids = set(sl.tables["PricebookEntry"]["Product2_Synthetic_Id"])
    acct_ids = set(sl.tables["Account"]["Synthetic_Id__c"])
    opp_ids = set(sl.tables["Opportunity"]["Synthetic_Id__c"])

    assert pbe_prod_ids == prod_ids
    parent_ids = set(sl.tables["Account"]["Parent_Synthetic_Id"].dropna())
    assert parent_ids.issubset(acct_ids)
    assert set(sl.tables["Contact"]["Account_Synthetic_Id"]).issubset(acct_ids)
    assert set(sl.tables["Opportunity"]["Account_Synthetic_Id"]).issubset(acct_ids)
    assert set(sl.tables["OpportunityLineItem"]["Opportunity_Synthetic_Id"]).issubset(opp_ids)
    assert set(sl.tables["OpportunityLineItem"]["Product2_Synthetic_Id"]).issubset(prod_ids)
    assert set(sl.tables["Contract"]["Account_Synthetic_Id"]).issubset(acct_ids)

    # Standard picklists applied by default so IsWon / IsClosed work out-of-the-box
    assert set(sl.tables["Opportunity"]["StageName"]).issubset(set(STANDARD_STAGE_MAP.values()))
    assert set(sl.tables["Lead"]["Status"]).issubset(set(STANDARD_LEAD_STATUS_MAP.values()))

    # OLI TotalPrice sums reconcile to Opportunity Amount
    oli_sums = sl.tables["OpportunityLineItem"].groupby("Opportunity_Synthetic_Id")["TotalPrice"].sum()
    for _, opp in sl.tables["Opportunity"].iterrows():
        syn = opp["Synthetic_Id__c"]
        assert abs(float(opp["Amount"]) - float(oli_sums.get(syn, 0.0))) < 0.05


def test_export_salesforce_csvs_writes_all_files_and_manifest(tmp_path: Path) -> None:
    sl = slice_for_salesforce(DB_PATH, profile_name="dev-edition-tight", seed=7)
    manifest_path = export_salesforce_csvs(sl, tmp_path)

    assert manifest_path.exists()
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert manifest["total_records"] <= 1200
    for fname in manifest["files"].values():
        assert (tmp_path / fname).exists()


def test_loader_standard_org_end_to_end_and_clean_rollback(tmp_path: Path) -> None:
    sl = slice_for_salesforce(DB_PATH, profile_name="dev-edition", max_records=600, seed=42)
    fake_sf = FakeSalesforce(storage_remaining_mb=4.8, include_custom_fields=False)
    console = Console(record=True)

    receipt = tmp_path / "receipt.json"
    loader = SalesforceLoader(fake_sf, console=console)
    report = loader.load(sl, dry_run=False, receipt_path=receipt)

    assert not report.dry_run
    assert receipt.exists()
    # Every object loaded with 0 failures
    for obj, res in report.results.items():
        assert res.failed == 0, f"{obj} had failures: {res.sample_errors}"
        assert res.created == len(sl.tables[obj])

    # Custom fields were NOT deployed, so no __c field was sent to Salesforce
    for rec in fake_sf.store["Opportunity"].values():
        assert not any(k.endswith("__c") for k in rec)
        assert "CreatedDate" not in rec  # audit_fields_createable=False

    # ParentId was linked in pass 2 for franchise child accounts
    linked_children = [a for a in fake_sf.store["Account"].values() if a.get("ParentId")]
    assert len(linked_children) == sl.summary["child_franchise_accounts"]

    # Contracts activated in pass 2
    activated = [c for c in fake_sf.store["Contract"].values() if c.get("Status") == "Activated"]
    assert len(activated) > 0

    # Clean rollback removes every single created record in reverse dependency order
    clean_summary = clean_salesforce_load(fake_sf, receipt_path=receipt, console=console)
    assert all(v["failed"] == 0 for v in clean_summary.values())
    assert all(len(bucket) == 0 for bucket in fake_sf.store.values())
    assert fake_sf.deleted_order.index("OpportunityLineItem") < fake_sf.deleted_order.index("Opportunity")
    assert fake_sf.deleted_order.index("Opportunity") < fake_sf.deleted_order.index("Account")


def test_loader_auto_populates_custom_fields_and_audit_dates_when_available(tmp_path: Path) -> None:
    sl = slice_for_salesforce(DB_PATH, profile_name="dev-edition", max_records=400, seed=11)
    fake_sf = FakeSalesforce(
        storage_remaining_mb=4.8,
        include_custom_fields=True,
        audit_fields_createable=True,
    )
    loader = SalesforceLoader(fake_sf, console=Console(record=True))
    report = loader.load(sl, dry_run=False, receipt_path=tmp_path / "receipt.json")

    assert "Total_ARR__c" in report.custom_fields_detected["Opportunity"]
    assert report.audit_fields_enabled is True
    sample_opp = next(iter(fake_sf.store["Opportunity"].values()))
    assert "Total_ARR__c" in sample_opp
    assert "Segment__c" in sample_opp
    assert "CreatedDate" in sample_opp


def test_loader_blocks_when_org_storage_insufficient() -> None:
    sl = slice_for_salesforce(DB_PATH, profile_name="dev-edition", seed=42)
    fake_sf = FakeSalesforce(storage_remaining_mb=1.0, storage_max_mb=5.0)
    loader = SalesforceLoader(fake_sf, console=Console(record=True))

    with pytest.raises(RuntimeError, match="Insufficient Salesforce Data Storage"):
        loader.load(sl, dry_run=True)


def test_soql_demo_runner_and_flattener() -> None:
    fake_sf = FakeSalesforce(include_custom_fields=True)
    results = run_soql_demo(fake_sf, console=Console(record=True))
    assert "top_open_opps" in results
    assert "pipeline_by_stage" in results
    assert "account_subqueries" in results
    assert "arr_by_segment" in results  # custom field bonus query auto-enabled!

    # Check nested flattening
    flat = flatten_soql_records(
        [
            {
                "attributes": {"type": "OpportunityLineItem"},
                "Quantity": 5,
                "Opportunity": {
                    "attributes": {"type": "Opportunity"},
                    "Name": "Big Deal",
                    "Account": {"attributes": {"type": "Account"}, "Name": "Acme Grill"},
                },
            }
        ]
    )
    assert list(flat.columns) == ["Quantity", "Opportunity.Name", "Opportunity.Account.Name"]
    assert flat.iloc[0]["Opportunity.Account.Name"] == "Acme Grill"


def test_revops_analytics_and_pdf_xlsx_reporting(tmp_path: Path) -> None:
    """Verify chained SOQL analytics, SVG charts, WeasyPrint PDF, and openpyxl XLSX generation."""
    from datetime import date
    from openpyxl import load_workbook

    from synthetic_crm.salesforce.analytics import (
        RevOpsAnalysisBundle,
        build_arr_by_segment_type,
        build_bookings_by_quarter,
        build_cross_sell_whitespace,
        build_franchise_rollup,
        build_open_pipeline_hygiene,
        build_pipeline_velocity_and_levers,
        build_product_pillar_mix,
    )
    from synthetic_crm.salesforce.reporting import export_revops_pdf, export_revops_xlsx
    import pandas as pd

    opps = pd.DataFrame(
        [
            {
                "Id": "006A", "Name": "Acme - New Biz", "AccountId": "001P", "Account.Name": "Acme HQ",
                "Type": "New Business", "StageName": "Closed Won", "Probability": 100,
                "IsClosed": True, "IsWon": True, "CloseDate": "2026-09-15", "CreatedDate": "2026-12-16T00:00:00Z",
                "Amount": 120000.0, "Segment__c": "Enterprise", "New_ARR__c": 120000.0,
                "Expansion_ARR__c": 0.0, "Renewal_ARR__c": 0.0, "Total_ARR__c": 120000.0,
                "Push_Count__c": 0, "Discount_Pct__c": 10.0, "NextStep": "Done", "Synthetic_Owner_Name__c": "Alex Rep",
            },
            {
                "Id": "006B", "Name": "Acme - Open Expansion", "AccountId": "001C", "Account.Name": "Acme West",
                "Type": "Expansion", "StageName": "Negotiation/Review", "Probability": 85,
                "IsClosed": False, "IsWon": False, "CloseDate": "2026-10-01", "CreatedDate": "2026-12-16T00:00:00Z",
                "Amount": 80000.0, "Segment__c": "Enterprise", "New_ARR__c": 0.0,
                "Expansion_ARR__c": 80000.0, "Renewal_ARR__c": 0.0, "Total_ARR__c": 80000.0,
                "Push_Count__c": 4, "Discount_Pct__c": 5.0, "NextStep": "", "Synthetic_Owner_Name__c": "Alex Rep",
            },
        ]
    )
    olis = pd.DataFrame(
        [
            {
                "OpportunityId": "006A", "Opportunity.AccountId": "001P", "Opportunity.Account.Name": "Acme HQ",
                "Opportunity.Segment__c": "Enterprise", "Product2.Product_Pillar__c": "Core POS & Hardware",
                "TotalPrice": 120000.0, "Total_ARR__c": 120000.0, "One_Time_Amount__c": 0.0, "Discount_Pct__c": 10.0,
            }
        ]
    )
    accts = pd.DataFrame(
        [
            {
                "Id": "001P", "Name": "Acme HQ", "ParentId": None, "Segment__c": "Enterprise",
                "Cuisine_Type__c": "Fast Casual", "Location_Count__c": 30, "Account_Status__c": "Customer",
                "Contacts": {"totalSize": 1, "records": [{"Name": "Pat CFO", "Title": "CFO", "Email": "pat@acme.test"}]},
                "Contracts": {"totalSize": 1, "records": [{"Status": "Activated", "Synthetic_Status__c": "Activated", "Contract_ARR__c": 120000.0}]},
            },
            {
                "Id": "001C", "Name": "Acme West", "ParentId": "001P", "Segment__c": "Enterprise",
                "Cuisine_Type__c": "Fast Casual", "Location_Count__c": 10, "Account_Status__c": "Customer",
                "Contacts": {"totalSize": 0, "records": []},
                "Contracts": {"totalSize": 0, "records": []},
            },
        ]
    )
    prods = pd.DataFrame(
        [
            {"Product_Pillar__c": "Core POS & Hardware"},
            {"Product_Pillar__c": "Payments & FinTech"},
        ]
    )

    arr_st = build_arr_by_segment_type(opps)
    qtr = build_bookings_by_quarter(opps)
    pil = build_product_pillar_mix(olis)
    vel, lev, stg = build_pipeline_velocity_and_levers(opps)
    hyg_deals, hyg_sum = build_open_pipeline_hygiene(opps, as_of_date=date(2026, 12, 16))
    fran = build_franchise_rollup(accts, opps)
    ws_pil, ws_tgt = build_cross_sell_whitespace(accts, olis, prods)

    assert len(fran) == 1
    assert int(fran.iloc[0]["Total_Locations"]) == 40
    assert hyg_deals.iloc[0]["Risk_Tier"] == "At Risk"
    assert len(ws_tgt) >= 1 and "Payments & FinTech" in ws_tgt.iloc[0]["Missing_Pillars"]

    bundle = RevOpsAnalysisBundle(
        instance_url="https://mock-dev.develop.my.salesforce.com",
        as_of_date=date(2026, 12, 16),
        api_calls=4,
        raw_opportunities=opps,
        raw_won_olis=olis,
        raw_accounts=accts,
        raw_products=prods,
        arr_by_segment_type=arr_st,
        bookings_by_quarter=qtr,
        product_pillar_mix=pil,
        pipeline_velocity=vel,
        velocity_levers=lev,
        open_pipeline_by_stage=stg,
        open_pipeline_hygiene=hyg_deals,
        hygiene_summary=hyg_sum,
        franchise_rollup=fran,
        whitespace_by_pillar=ws_pil,
        whitespace_targets=ws_tgt,
        kpis={
            "total_won_arr": 120000.0, "won_deals": 1, "blended_win_rate_pct": 100.0,
            "open_pipeline_arr": 80000.0, "weighted_pipeline_arr": 68000.0, "open_deals": 1,
            "quarterly_velocity_arr": 80000.0, "at_risk_pipeline_arr": 80000.0,
            "at_risk_pipeline_pct": 100.0, "cross_sell_whitespace_tam": 30000.0,
            "franchise_groups": 1, "customer_accounts": 2,
        },
        reconciliation={"arr_component_variance": 0.0, "opp_vs_oli_tcv_variance": 0.0, "all_passed": True},
    )

    pdf_out, html_out = export_revops_pdf(bundle, tmp_path / "brief.pdf")
    xlsx_out = export_revops_xlsx(bundle, tmp_path / "workbook.xlsx")

    assert pdf_out.exists() and pdf_out.stat().st_size > 10_000
    assert html_out.exists() and "TableStack" in html_out.read_text(encoding="utf-8")
    assert xlsx_out.exists() and xlsx_out.stat().st_size > 5_000

    wb = load_workbook(xlsx_out, data_only=False)
    assert len(wb.sheetnames) == 9
    assert "Pipeline Velocity & Levers" in wb.sheetnames
    assert "Raw_Opportunities" in wb.sheetnames
    assert "Raw_Won_OLIs" in wb.sheetnames
    # Verify live Excel formulas across Executive Summary, ARR, Velocity & Hygiene
    assert str(wb["Executive Summary"]["B5"].value).startswith("='ARR by Segment & Type'!")
    assert str(wb["ARR by Segment & Type"]["I5"].value).startswith("=SUMIFS(Raw_Opportunities!")
    ws_vel = wb["Pipeline Velocity & Levers"]
    assert str(ws_vel["I5"].value).startswith("=IFERROR(")
    assert str(ws_vel["J5"].value) == "=I5*90"
    assert str(wb["Open Pipeline Hygiene"]["Q11"].value).startswith("=IF(OR(")
