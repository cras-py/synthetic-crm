"""Salesforce Developer Edition slicer, CSV exporter, simple-salesforce loader, and SOQL demo."""

from synthetic_crm.salesforce.slicer import (
    ORG_PROFILES,
    OrgLimitsProfile,
    SalesforceSlice,
    export_salesforce_csvs,
    slice_for_salesforce,
)

__all__ = [
    "ORG_PROFILES",
    "OrgLimitsProfile",
    "SalesforceSlice",
    "export_salesforce_csvs",
    "slice_for_salesforce",
]
