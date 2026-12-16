"""Batched simple-salesforce loader and cleanup utility.

Key Developer Edition safeguards built into this loader:
  - Pre-flight check against live org `DataStorageMB` and `DailyApiRequests` limits.
  - Inspects `describe()` on each object so it works out-of-the-box on a brand-new
    untouched Developer Edition org (standard fields only) AND automatically populates
    custom RevOps fields (`*__c`) when `salesforce/force-app` metadata is deployed.
  - Uses Composite SObject Collections API (200 records/request), keeping a ~2,000-row
    load under ~25 API calls (out of 15,000/day).
  - Handles Standard Price Book lookup, PricebookEntry creation, 2-pass Account ParentId,
    OpportunityLineItem TotalPrice rollup, and Draft -> Activated Contracts.
  - Writes a load receipt JSON so `clean_salesforce_load()` can cleanly roll back every
    inserted record in reverse dependency order without touching pre-seeded org data.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
import json
import math
from pathlib import Path
from typing import Any

import pandas as pd
from rich.console import Console
from rich.table import Table

from synthetic_crm.salesforce.slicer import SalesforceSlice

COMPOSITE_BATCH_SIZE = 200

# Helper columns added by the slicer that are NOT Salesforce fields themselves
INTERNAL_LOOKUP_COLS: set[str] = {
    "Parent_Synthetic_Id",
    "Account_Synthetic_Id",
    "Opportunity_Synthetic_Id",
    "Product2_Synthetic_Id",
    "Target_Status",
}


@dataclass
class ObjectLoadResult:
    object_name: str
    attempted: int = 0
    created: int = 0
    reused: int = 0
    updated: int = 0
    failed: int = 0
    sample_errors: list[str] = field(default_factory=list)


@dataclass
class LoadReport:
    instance_url: str
    dry_run: bool
    api_calls: int
    results: dict[str, ObjectLoadResult]
    created_ids: dict[str, list[str]]
    custom_fields_detected: dict[str, list[str]]
    audit_fields_enabled: bool
    receipt_path: Path | None = None


def _is_missing(val: Any) -> bool:
    if val is None:
        return True
    if isinstance(val, float) and math.isnan(val):
        return True
    if isinstance(val, str) and val == "":
        return True
    try:
        return bool(pd.isna(val))
    except (TypeError, ValueError):
        return False


def _to_json_value(val: Any) -> Any:
    if hasattr(val, "item"):  # numpy scalar
        return val.item()
    return val


class SalesforceLoader:
    """Load a SalesforceSlice into a Salesforce org via simple-salesforce."""

    def __init__(self, sf: Any, console: Console | None = None) -> None:
        self.sf = sf
        self.console = console or Console()
        self.api_calls = 0
        self._describe_cache: dict[str, dict[str, Any]] = {}

    def _describe(self, obj_name: str) -> dict[str, Any]:
        if obj_name not in self._describe_cache:
            self.api_calls += 1
            self._describe_cache[obj_name] = getattr(self.sf, obj_name).describe()
        return self._describe_cache[obj_name]

    def _field_meta(self, obj_name: str) -> tuple[set[str], dict[str, dict[str, Any]]]:
        desc = self._describe(obj_name)
        fields = {f["name"]: f for f in desc.get("fields", [])}
        createable = {name for name, meta in fields.items() if meta.get("createable")}
        return createable, fields

    def _check_org_limits(self, sf_slice: SalesforceSlice, force: bool = False) -> dict[str, Any]:
        self.api_calls += 1
        limits = self.sf.limits()
        storage = limits.get("DataStorageMB", {})
        api_lim = limits.get("DailyApiRequests", {})

        rem_mb = float(storage.get("Remaining", 9999))
        max_mb = float(storage.get("Max", 5))
        rem_api = int(api_lim.get("Remaining", 15000))
        needed_mb = sf_slice.estimated_storage_mb

        # Leave at least 0.15 MB safety margin unless --force
        if not force and needed_mb > max(0.0, rem_mb - 0.15):
            safe_records = max(50, int(((max(0.0, rem_mb - 0.3)) * 1024 * 1024) // sf_slice.profile.bytes_per_record))
            raise RuntimeError(
                f"Insufficient Salesforce Data Storage: need ~{needed_mb:.2f} MB "
                f"({sf_slice.total_records:,} records), but org has only {rem_mb:.2f} MB / {max_mb:.2f} MB remaining.\n"
                f"Either clean old test data (`synthetic-crm sf-clean`) or re-run with `--max-records {safe_records}`."
            )

        est_api_calls = 15 + sum(math.ceil(len(df) / COMPOSITE_BATCH_SIZE) for df in sf_slice.tables.values())
        if not force and est_api_calls > rem_api:
            raise RuntimeError(
                f"Insufficient Daily API Requests: need ~{est_api_calls}, remaining {rem_api}."
            )

        return {
            "storage_remaining_mb": rem_mb,
            "storage_max_mb": max_mb,
            "api_remaining": rem_api,
            "estimated_api_calls": est_api_calls,
        }

    def _sanitize_record(
        self,
        obj_name: str,
        raw_record: dict[str, Any],
        createable: set[str],
        field_meta: dict[str, dict[str, Any]],
    ) -> dict[str, Any]:
        """Keep only createable fields and coerce restricted / State-Country picklists cleanly."""
        rec = dict(raw_record)

        # Handle orgs with Salesforce State & Country/Territory Picklists enabled:
        # 2-letter ISO codes ("US", "TX") must go into *Code fields instead of full-name fields.
        if obj_name == "Account" and "BillingCountryCode" in createable:
            if not _is_missing(rec.get("BillingCountry")) and len(str(rec["BillingCountry"])) == 2:
                rec["BillingCountryCode"] = str(rec.pop("BillingCountry")).upper()
            if not _is_missing(rec.get("BillingState")) and len(str(rec["BillingState"])) == 2:
                rec["BillingStateCode"] = str(rec.pop("BillingState")).upper()
        elif obj_name == "Lead" and "CountryCode" in createable:
            if not _is_missing(rec.get("Country")) and len(str(rec["Country"])) == 2:
                rec["CountryCode"] = str(rec.pop("Country")).upper()
            if not _is_missing(rec.get("State")) and len(str(rec["State"])) == 2:
                rec["StateCode"] = str(rec.pop("State")).upper()

        clean: dict[str, Any] = {"attributes": {"type": obj_name}}
        for k, v in rec.items():
            if k in INTERNAL_LOOKUP_COLS or k not in createable or _is_missing(v):
                continue
            val = _to_json_value(v)
            meta = field_meta.get(k, {})
            if meta.get("type") == "picklist" and meta.get("restrictedPicklist"):
                valid_vals = {
                    p["value"] for p in meta.get("picklistValues", []) if p.get("active", True)
                }
                if valid_vals and str(val) not in valid_vals:
                    # Skip incompatible restricted picklist value (still preserved in Description)
                    continue
            clean[k] = val
        return clean

    def _composite_create(
        self,
        records: list[dict[str, Any]],
        result: ObjectLoadResult,
    ) -> list[str | None]:
        """Insert records in 200-record Composite SObject Collection batches."""
        ids: list[str | None] = []
        for i in range(0, len(records), COMPOSITE_BATCH_SIZE):
            batch = records[i : i + COMPOSITE_BATCH_SIZE]
            self.api_calls += 1
            resp = self.sf.restful(
                "composite/sobjects",
                method="POST",
                json={"allOrNone": False, "records": batch},
            )
            for item in resp:
                if item.get("success"):
                    ids.append(item["id"])
                    result.created += 1
                else:
                    ids.append(None)
                    result.failed += 1
                    errs = item.get("errors", [])
                    if errs and len(result.sample_errors) < 5:
                        msg = "; ".join(
                            f"{e.get('statusCode', 'ERR')}: {e.get('message', '')}" for e in errs
                        )
                        result.sample_errors.append(msg)
        return ids

    def _composite_update(
        self,
        records: list[dict[str, Any]],
        result: ObjectLoadResult,
    ) -> None:
        """Update records in 200-record Composite SObject Collection batches."""
        for i in range(0, len(records), COMPOSITE_BATCH_SIZE):
            batch = records[i : i + COMPOSITE_BATCH_SIZE]
            self.api_calls += 1
            resp = self.sf.restful(
                "composite/sobjects",
                method="PATCH",
                json={"allOrNone": False, "records": batch},
            )
            for item in resp:
                if item.get("success"):
                    result.updated += 1
                else:
                    errs = item.get("errors", [])
                    if errs and len(result.sample_errors) < 5:
                        msg = "; ".join(
                            f"{e.get('statusCode', 'ERR')}: {e.get('message', '')}" for e in errs
                        )
                        result.sample_errors.append(f"[update] {msg}")

    def _query_standard_pricebook_id(self) -> str:
        self.api_calls += 1
        res = self.sf.query("SELECT Id FROM Pricebook2 WHERE IsStandard = true LIMIT 1")
        recs = res.get("records", [])
        if not recs:
            raise RuntimeError(
                "Could not find Standard Price Book (`Pricebook2 WHERE IsStandard = true`). "
                "Open Products/Price Books once in Salesforce Setup to initialize it."
            )
        return str(recs[0]["Id"])

    def load(
        self,
        sf_slice: SalesforceSlice,
        dry_run: bool = False,
        force: bool = False,
        activate_contracts: bool = True,
        receipt_path: str | Path | None = None,
    ) -> LoadReport:
        """Load the full SalesforceSlice in dependency order."""
        limits_info = self._check_org_limits(sf_slice, force=force)
        self.console.print(
            f"[cyan]Org pre-flight OK[/cyan] — Data Storage remaining: "
            f"[bold]{limits_info['storage_remaining_mb']:.2f} MB[/bold] / {limits_info['storage_max_mb']:.2f} MB "
            f"(need ~{sf_slice.estimated_storage_mb:.2f} MB) | "
            f"API remaining: {limits_info['api_remaining']:,}"
        )

        # Describe all objects we will touch so we know exact createable/custom fields
        target_objects = list(sf_slice.tables.keys())
        meta_by_obj: dict[str, tuple[set[str], dict[str, dict[str, Any]]]] = {}
        custom_fields_detected: dict[str, list[str]] = {}
        for obj in target_objects:
            createable, fmeta = self._field_meta(obj)
            meta_by_obj[obj] = (createable, fmeta)
            df_cols = set(sf_slice.tables[obj].columns)
            custom_fields_detected[obj] = sorted(c for c in df_cols if c.endswith("__c") and c in createable)

        acct_createable = meta_by_obj["Account"][0]
        audit_fields_enabled = "CreatedDate" in acct_createable

        total_custom = sum(len(v) for v in custom_fields_detected.values())
        if total_custom > 0:
            self.console.print(
                f"[green]Detected {total_custom} deployed custom RevOps fields across org objects.[/green]"
            )
        else:
            self.console.print(
                "[yellow]No custom `*__c` fields detected — loading cleanly into 100% standard Salesforce fields.[/yellow]"
            )
        if not audit_fields_enabled:
            self.console.print(
                "[dim]Audit fields (`CreatedDate`) not createable; Salesforce will stamp current timestamp.[/dim]"
            )

        std_pb_id = self._query_standard_pricebook_id()

        results: dict[str, ObjectLoadResult] = {obj: ObjectLoadResult(obj) for obj in target_objects}
        id_map: dict[str, dict[str, str]] = {obj: {} for obj in target_objects}
        created_ids: dict[str, list[str]] = {obj: [] for obj in target_objects}

        if dry_run:
            for obj, df in sf_slice.tables.items():
                results[obj].attempted = len(df)
            return LoadReport(
                instance_url=f"https://{getattr(self.sf, 'sf_instance', '')}",
                dry_run=True,
                api_calls=self.api_calls,
                results=results,
                created_ids=created_ids,
                custom_fields_detected=custom_fields_detected,
                audit_fields_enabled=audit_fields_enabled,
            )

        # ------------------------------------------------------------------
        # 1. Product2 (reuse existing products by ProductCode if already present)
        # ------------------------------------------------------------------
        prod_df = sf_slice.tables["Product2"]
        prod_res = results["Product2"]
        prod_res.attempted = len(prod_df)
        self.api_calls += 1
        existing_prods_q = self.sf.query_all(
            "SELECT Id, ProductCode FROM Product2 WHERE ProductCode != null"
        )
        existing_by_code = {
            r["ProductCode"]: r["Id"] for r in existing_prods_q.get("records", []) if r.get("ProductCode")
        }

        prod_createable, prod_meta = meta_by_obj["Product2"]
        to_insert_prods: list[dict[str, Any]] = []
        to_insert_prod_syn_ids: list[str] = []
        for _, row in prod_df.iterrows():
            syn_id = str(row["Synthetic_Id__c"])
            code = str(row["ProductCode"])
            if code in existing_by_code:
                id_map["Product2"][syn_id] = existing_by_code[code]
                prod_res.reused += 1
            else:
                to_insert_prods.append(
                    self._sanitize_record("Product2", row.to_dict(), prod_createable, prod_meta)
                )
                to_insert_prod_syn_ids.append(syn_id)

        if to_insert_prods:
            new_ids = self._composite_create(to_insert_prods, prod_res)
            for syn_id, sf_id in zip(to_insert_prod_syn_ids, new_ids):
                if sf_id:
                    id_map["Product2"][syn_id] = sf_id
                    created_ids["Product2"].append(sf_id)

        # ------------------------------------------------------------------
        # 2. PricebookEntry (Standard Price Book, reuse existing entries)
        # ------------------------------------------------------------------
        pbe_df = sf_slice.tables["PricebookEntry"]
        pbe_res = results["PricebookEntry"]
        pbe_res.attempted = len(pbe_df)
        self.api_calls += 1
        existing_pbe_q = self.sf.query_all(
            f"SELECT Id, Product2Id FROM PricebookEntry WHERE Pricebook2Id = '{std_pb_id}'"
        )
        existing_pbe_by_prod = {
            r["Product2Id"]: r["Id"] for r in existing_pbe_q.get("records", []) if r.get("Product2Id")
        }

        pbe_createable, pbe_meta = meta_by_obj["PricebookEntry"]
        to_insert_pbes: list[dict[str, Any]] = []
        to_insert_pbe_prod_syn_ids: list[str] = []
        for _, row in pbe_df.iterrows():
            prod_syn_id = str(row["Product2_Synthetic_Id"])
            sf_prod_id = id_map["Product2"].get(prod_syn_id)
            if not sf_prod_id:
                pbe_res.failed += 1
                continue
            if sf_prod_id in existing_pbe_by_prod:
                id_map["PricebookEntry"][prod_syn_id] = existing_pbe_by_prod[sf_prod_id]
                pbe_res.reused += 1
            else:
                rec = row.to_dict()
                rec["Pricebook2Id"] = std_pb_id
                rec["Product2Id"] = sf_prod_id
                to_insert_pbes.append(
                    self._sanitize_record("PricebookEntry", rec, pbe_createable, pbe_meta)
                )
                to_insert_pbe_prod_syn_ids.append(prod_syn_id)

        if to_insert_pbes:
            new_pbe_ids = self._composite_create(to_insert_pbes, pbe_res)
            for prod_syn_id, sf_id in zip(to_insert_pbe_prod_syn_ids, new_pbe_ids):
                if sf_id:
                    id_map["PricebookEntry"][prod_syn_id] = sf_id
                    created_ids["PricebookEntry"].append(sf_id)

        # ------------------------------------------------------------------
        # 3. Account (Pass 1: insert; Pass 2: update ParentId)
        # ------------------------------------------------------------------
        acct_df = sf_slice.tables["Account"]
        acct_res = results["Account"]
        acct_res.attempted = len(acct_df)
        acct_createable, acct_meta = meta_by_obj["Account"]

        acct_payloads = [
            self._sanitize_record("Account", row.to_dict(), acct_createable, acct_meta)
            for _, row in acct_df.iterrows()
        ]
        acct_syn_ids = [str(x) for x in acct_df["Synthetic_Id__c"].tolist()]
        new_acct_ids = self._composite_create(acct_payloads, acct_res)
        for syn_id, sf_id in zip(acct_syn_ids, new_acct_ids):
            if sf_id:
                id_map["Account"][syn_id] = sf_id
                created_ids["Account"].append(sf_id)

        # Pass 2: link ParentId for franchise child accounts
        parent_updates: list[dict[str, Any]] = []
        for _, row in acct_df.iterrows():
            parent_syn = row.get("Parent_Synthetic_Id")
            if _is_missing(parent_syn):
                continue
            child_sf = id_map["Account"].get(str(row["Synthetic_Id__c"]))
            parent_sf = id_map["Account"].get(str(parent_syn))
            if child_sf and parent_sf:
                parent_updates.append(
                    {"attributes": {"type": "Account"}, "id": child_sf, "ParentId": parent_sf}
                )
        if parent_updates:
            self._composite_update(parent_updates, acct_res)

        # ------------------------------------------------------------------
        # 4. Contact
        # ------------------------------------------------------------------
        con_df = sf_slice.tables["Contact"]
        con_res = results["Contact"]
        con_res.attempted = len(con_df)
        con_createable, con_meta = meta_by_obj["Contact"]

        con_payloads: list[dict[str, Any]] = []
        con_syn_ids: list[str] = []
        for _, row in con_df.iterrows():
            acct_sf = id_map["Account"].get(str(row["Account_Synthetic_Id"]))
            if not acct_sf:
                con_res.failed += 1
                continue
            rec = row.to_dict()
            rec["AccountId"] = acct_sf
            con_payloads.append(self._sanitize_record("Contact", rec, con_createable, con_meta))
            con_syn_ids.append(str(row["Synthetic_Id__c"]))

        if con_payloads:
            new_con_ids = self._composite_create(con_payloads, con_res)
            for syn_id, sf_id in zip(con_syn_ids, new_con_ids):
                if sf_id:
                    id_map["Contact"][syn_id] = sf_id
                    created_ids["Contact"].append(sf_id)

        # ------------------------------------------------------------------
        # 5. Lead
        # ------------------------------------------------------------------
        lead_df = sf_slice.tables["Lead"]
        lead_res = results["Lead"]
        lead_res.attempted = len(lead_df)
        lead_createable, lead_meta = meta_by_obj["Lead"]

        if len(lead_df):
            lead_payloads = [
                self._sanitize_record("Lead", row.to_dict(), lead_createable, lead_meta)
                for _, row in lead_df.iterrows()
            ]
            lead_syn_ids = [str(x) for x in lead_df["Synthetic_Id__c"].tolist()]
            new_lead_ids = self._composite_create(lead_payloads, lead_res)
            for syn_id, sf_id in zip(lead_syn_ids, new_lead_ids):
                if sf_id:
                    id_map["Lead"][syn_id] = sf_id
                    created_ids["Lead"].append(sf_id)

        # ------------------------------------------------------------------
        # 6. Opportunity (attached to Standard Price Book)
        # ------------------------------------------------------------------
        opp_df = sf_slice.tables["Opportunity"]
        opp_res = results["Opportunity"]
        opp_res.attempted = len(opp_df)
        opp_createable, opp_meta = meta_by_obj["Opportunity"]

        opp_payloads: list[dict[str, Any]] = []
        opp_syn_ids: list[str] = []
        for _, row in opp_df.iterrows():
            acct_sf = id_map["Account"].get(str(row["Account_Synthetic_Id"]))
            if not acct_sf:
                opp_res.failed += 1
                continue
            rec = row.to_dict()
            rec["AccountId"] = acct_sf
            rec["Pricebook2Id"] = std_pb_id
            opp_payloads.append(self._sanitize_record("Opportunity", rec, opp_createable, opp_meta))
            opp_syn_ids.append(str(row["Synthetic_Id__c"]))

        if opp_payloads:
            new_opp_ids = self._composite_create(opp_payloads, opp_res)
            for syn_id, sf_id in zip(opp_syn_ids, new_opp_ids):
                if sf_id:
                    id_map["Opportunity"][syn_id] = sf_id
                    created_ids["Opportunity"].append(sf_id)

        # ------------------------------------------------------------------
        # 7. OpportunityLineItem
        # ------------------------------------------------------------------
        oli_df = sf_slice.tables["OpportunityLineItem"]
        oli_res = results["OpportunityLineItem"]
        oli_res.attempted = len(oli_df)
        oli_createable, oli_meta = meta_by_obj["OpportunityLineItem"]

        oli_payloads: list[dict[str, Any]] = []
        oli_syn_ids: list[str] = []
        for _, row in oli_df.iterrows():
            opp_sf = id_map["Opportunity"].get(str(row["Opportunity_Synthetic_Id"]))
            pbe_sf = id_map["PricebookEntry"].get(str(row["Product2_Synthetic_Id"]))
            if not opp_sf or not pbe_sf:
                oli_res.failed += 1
                continue
            rec = row.to_dict()
            rec["OpportunityId"] = opp_sf
            rec["PricebookEntryId"] = pbe_sf
            oli_payloads.append(
                self._sanitize_record("OpportunityLineItem", rec, oli_createable, oli_meta)
            )
            oli_syn_ids.append(str(row["Synthetic_Id__c"]))

        if oli_payloads:
            new_oli_ids = self._composite_create(oli_payloads, oli_res)
            for syn_id, sf_id in zip(oli_syn_ids, new_oli_ids):
                if sf_id:
                    id_map["OpportunityLineItem"][syn_id] = sf_id
                    created_ids["OpportunityLineItem"].append(sf_id)

        # ------------------------------------------------------------------
        # 8. Contract (optional; Draft first, then optionally Activated)
        # ------------------------------------------------------------------
        if "Contract" in sf_slice.tables and len(sf_slice.tables["Contract"]):
            ct_df = sf_slice.tables["Contract"]
            ct_res = results["Contract"]
            ct_res.attempted = len(ct_df)
            ct_createable, ct_meta = meta_by_obj["Contract"]

            ct_payloads: list[dict[str, Any]] = []
            ct_syn_ids: list[str] = []
            ct_target_status: list[str] = []
            for _, row in ct_df.iterrows():
                acct_sf = id_map["Account"].get(str(row["Account_Synthetic_Id"]))
                if not acct_sf:
                    ct_res.failed += 1
                    continue
                rec = row.to_dict()
                rec["AccountId"] = acct_sf
                rec["Status"] = "Draft"
                ct_payloads.append(self._sanitize_record("Contract", rec, ct_createable, ct_meta))
                ct_syn_ids.append(str(row["Synthetic_Id__c"]))
                ct_target_status.append(str(row.get("Target_Status", "Draft")))

            if ct_payloads:
                new_ct_ids = self._composite_create(ct_payloads, ct_res)
                activate_updates: list[dict[str, Any]] = []
                for syn_id, sf_id, target_st in zip(ct_syn_ids, new_ct_ids, ct_target_status):
                    if sf_id:
                        id_map["Contract"][syn_id] = sf_id
                        created_ids["Contract"].append(sf_id)
                        if activate_contracts and target_st in ("Activated", "Renewed"):
                            activate_updates.append(
                                {
                                    "attributes": {"type": "Contract"},
                                    "id": sf_id,
                                    "Status": "Activated",
                                }
                            )
                if activate_updates:
                    self._composite_update(activate_updates, ct_res)

        saved_receipt: Path | None = None
        if receipt_path is not None:
            saved_receipt = Path(receipt_path)
            saved_receipt.parent.mkdir(parents=True, exist_ok=True)
            receipt_data = {
                "timestamp_utc": datetime.now(timezone.utc).isoformat(),
                "instance_url": f"https://{getattr(self.sf, 'sf_instance', '')}",
                "profile": sf_slice.profile.name,
                "seed": sf_slice.seed,
                "api_calls": self.api_calls,
                "created_ids": created_ids,
            }
            saved_receipt.write_text(json.dumps(receipt_data, indent=2), encoding="utf-8")

        return LoadReport(
            instance_url=f"https://{getattr(self.sf, 'sf_instance', '')}",
            dry_run=False,
            api_calls=self.api_calls,
            results=results,
            created_ids=created_ids,
            custom_fields_detected=custom_fields_detected,
            audit_fields_enabled=audit_fields_enabled,
            receipt_path=saved_receipt,
        )


def clean_salesforce_load(
    sf: Any,
    receipt_path: str | Path,
    console: Console | None = None,
) -> dict[str, dict[str, int]]:
    """Delete all records created in a prior load receipt in reverse dependency order."""
    console = console or Console()
    path = Path(receipt_path)
    if not path.exists():
        raise FileNotFoundError(f"Load receipt not found: {path}")

    receipt = json.loads(path.read_text(encoding="utf-8"))
    created_ids: dict[str, list[str]] = receipt.get("created_ids", {})

    # Clear Account.ParentId before deleting Accounts so parent rows can be deleted cleanly
    acct_ids = created_ids.get("Account", [])
    if acct_ids:
        for i in range(0, len(acct_ids), COMPOSITE_BATCH_SIZE):
            batch = acct_ids[i : i + COMPOSITE_BATCH_SIZE]
            sf.restful(
                "composite/sobjects",
                method="PATCH",
                json={
                    "allOrNone": False,
                    "records": [
                        {"attributes": {"type": "Account"}, "id": aid, "ParentId": None}
                        for aid in batch
                    ],
                },
            )

    delete_order = [
        "OpportunityLineItem",
        "Contract",
        "Opportunity",
        "Contact",
        "Lead",
        "Account",
        "PricebookEntry",
        "Product2",
    ]
    summary: dict[str, dict[str, int]] = {}
    for obj in delete_order:
        ids = created_ids.get(obj, [])
        if not ids:
            continue
        deleted = 0
        failed = 0
        for i in range(0, len(ids), COMPOSITE_BATCH_SIZE):
            batch = ids[i : i + COMPOSITE_BATCH_SIZE]
            resp = sf.restful(
                f"composite/sobjects?ids={','.join(batch)}&allOrNone=false",
                method="DELETE",
            )
            for item in resp:
                if item.get("success"):
                    deleted += 1
                else:
                    failed += 1
        summary[obj] = {"attempted": len(ids), "deleted": deleted, "failed": failed}
        console.print(f"  {obj}: deleted {deleted}/{len(ids)}" + (f" ({failed} failed)" if failed else ""))

    return summary


def print_load_report(report: LoadReport, console: Console | None = None) -> None:
    """Render a concise Rich table summarizing a Salesforce load run."""
    console = console or Console()
    mode = "DRY RUN" if report.dry_run else "LOADED"
    tbl = Table(title=f"Salesforce Load Summary ({mode}) — {report.instance_url}")
    tbl.add_column("Object", style="cyan")
    tbl.add_column("Attempted", justify="right")
    tbl.add_column("Created", justify="right", style="green")
    tbl.add_column("Reused", justify="right", style="yellow")
    tbl.add_column("Updated", justify="right", style="blue")
    tbl.add_column("Failed", justify="right", style="red")
    tbl.add_column("Custom Fields", justify="right")

    tot_att = tot_cre = tot_reu = tot_upd = tot_fail = 0
    for obj, res in report.results.items():
        tot_att += res.attempted
        tot_cre += res.created
        tot_reu += res.reused
        tot_upd += res.updated
        tot_fail += res.failed
        tbl.add_row(
            obj,
            f"{res.attempted:,}",
            f"{res.created:,}",
            f"{res.reused:,}",
            f"{res.updated:,}",
            f"{res.failed:,}",
            str(len(report.custom_fields_detected.get(obj, []))),
        )
    tbl.add_section()
    tbl.add_row(
        "TOTAL",
        f"{tot_att:,}",
        f"{tot_cre:,}",
        f"{tot_reu:,}",
        f"{tot_upd:,}",
        f"{tot_fail:,}",
        str(sum(len(v) for v in report.custom_fields_detected.values())),
        style="bold",
    )
    console.print(tbl)
    console.print(f"Total Salesforce API calls used: [bold]{report.api_calls}[/bold]")
    if report.receipt_path:
        console.print(f"Rollback receipt saved to: [bold]{report.receipt_path}[/bold]")

    # Surface sample errors if any occurred
    for obj, res in report.results.items():
        if res.sample_errors:
            console.print(f"[red]Sample errors on {obj}:[/red]")
            for err in res.sample_errors:
                console.print(f"  - {err}")
