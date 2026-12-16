"""Authentication helpers returning a configured simple_salesforce.Salesforce client.

Supports (in priority order):
  1. Salesforce CLI session (`sf org display --target-org <alias> --json`) — recommended
     for MFA-enabled free Developer Edition orgs (no security token or Connected App needed).
  2. Direct access token (`instance_url` + `access_token`, or `SF_INSTANCE_URL` + `SF_ACCESS_TOKEN`).
  3. OAuth2 Client Credentials (`SF_DOMAIN` + `SF_CONSUMER_KEY` + `SF_CONSUMER_SECRET`).
  4. Username + Password + Security Token (`SF_USERNAME` + `SF_PASSWORD` + `SF_SECURITY_TOKEN`).
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from typing import Any


def _import_simple_salesforce() -> Any:
    try:
        from simple_salesforce import Salesforce
    except ImportError as exc:
        raise RuntimeError(
            "simple-salesforce is not installed. Run: uv sync --extra salesforce"
        ) from exc
    return Salesforce


def _parse_sf_json(stdout: str, stderr: str, cmd_desc: str) -> dict[str, Any]:
    """Parse JSON from Salesforce CLI stdout, tolerating leading warning/banner text."""
    text = (stdout or "").strip()
    if not text:
        raise RuntimeError(
            f"Salesforce CLI returned empty output for `{cmd_desc}`. stderr: {(stderr or '').strip()}"
        )
    idx = text.find("{")
    if idx > 0:
        text = text[idx:]
    return json.loads(text)


def _auth_from_sf_cli(target_org: str) -> tuple[str, str]:
    """Read instanceUrl and accessToken from an authenticated Salesforce CLI org."""
    cli_bin = shutil.which("sf") or shutil.which("sfdx")
    if not cli_bin:
        raise RuntimeError(
            "Salesforce CLI (`sf`) not found on PATH. Install it from "
            "https://developer.salesforce.com/tools/salesforcecli or pass "
            "--instance-url/--access-token (or SF_USERNAME/SF_PASSWORD/SF_SECURITY_TOKEN)."
        )

    sf_env = {
        **os.environ,
        "SF_NO_COLOR": "true",
        "NO_COLOR": "1",
        "SF_AUTOUPDATE_DISABLE": "true",
        "SF_DISABLE_AUTOUPDATE": "true",
    }

    cmd = [cli_bin, "org", "display", "--target-org", target_org, "--json"]
    proc = subprocess.run(
        cmd,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        env=sf_env,
        check=False,
    )
    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout).strip()
        raise RuntimeError(
            f"Failed to read org '{target_org}' via Salesforce CLI. "
            f"Have you run `sf org login web --alias {target_org}`?\nDetails: {err}"
        )

    payload = _parse_sf_json(proc.stdout, proc.stderr, "sf org display")
    result = payload.get("result", {})
    instance_url = result.get("instanceUrl")
    access_token = result.get("accessToken")

    # Salesforce CLI v2.162+ redacts accessToken in `sf org display`; fetch it via
    # `sf org auth show-access-token --json` when redacted or absent.
    if not access_token or "REDACTED" in str(access_token):
        tok_cmd = [cli_bin, "org", "auth", "show-access-token", "--target-org", target_org, "--json"]
        tok_proc = subprocess.run(
            tok_cmd,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            env=sf_env,
            check=False,
        )
        if tok_proc.returncode == 0:
            tok_payload = _parse_sf_json(tok_proc.stdout, tok_proc.stderr, "sf org auth show-access-token")
            access_token = tok_payload.get("result", {}).get("accessToken")

    if not instance_url or not access_token or "REDACTED" in str(access_token):
        raise RuntimeError(
            f"Salesforce CLI returned incomplete auth info for '{target_org}'. "
            f"Try re-authenticating: `sf org login web --alias {target_org}`"
        )
    return str(instance_url), str(access_token)


def connect_salesforce(
    target_org: str | None = None,
    instance_url: str | None = None,
    access_token: str | None = None,
    username: str | None = None,
    password: str | None = None,
    security_token: str | None = None,
    consumer_key: str | None = None,
    consumer_secret: str | None = None,
    domain: str | None = None,
    api_version: str = "62.0",
) -> Any:
    """Create and return a `simple_salesforce.Salesforce` client."""
    Salesforce = _import_simple_salesforce()

    # 1. Salesforce CLI org alias (explicit flag or SF_TARGET_ORG env var)
    cli_org = target_org or os.environ.get("SF_TARGET_ORG")
    if cli_org and not (instance_url and access_token):
        url, token = _auth_from_sf_cli(cli_org)
        return Salesforce(instance_url=url, session_id=token, version=api_version)

    # 2. Direct instance URL + access token
    url = instance_url or os.environ.get("SF_INSTANCE_URL")
    token = access_token or os.environ.get("SF_ACCESS_TOKEN")
    if url and token:
        return Salesforce(instance_url=url, session_id=token, version=api_version)

    # 3. OAuth2 Client Credentials (External Client App / Connected App)
    ck = consumer_key or os.environ.get("SF_CONSUMER_KEY")
    cs = consumer_secret or os.environ.get("SF_CONSUMER_SECRET")
    dom = domain or os.environ.get("SF_DOMAIN")
    if ck and cs and dom:
        return Salesforce(
            consumer_key=ck,
            consumer_secret=cs,
            domain=dom,
            version=api_version,
        )

    # 4. Legacy Username + Password + Security Token
    user = username or os.environ.get("SF_USERNAME")
    pwd = password or os.environ.get("SF_PASSWORD")
    sec = security_token if security_token is not None else os.environ.get("SF_SECURITY_TOKEN", "")
    if user and pwd:
        kwargs: dict[str, Any] = {
            "username": user,
            "password": pwd,
            "security_token": sec,
            "version": api_version,
        }
        if dom:
            kwargs["domain"] = dom
        return Salesforce(**kwargs)

    raise RuntimeError(
        "No Salesforce credentials provided. Use one of:\n"
        "  1. Salesforce CLI (recommended for MFA Dev orgs): --target-org <alias> (or SF_TARGET_ORG)\n"
        "  2. Access token: SF_INSTANCE_URL + SF_ACCESS_TOKEN\n"
        "  3. OAuth Client Credentials: SF_DOMAIN + SF_CONSUMER_KEY + SF_CONSUMER_SECRET\n"
        "  4. Password login: SF_USERNAME + SF_PASSWORD + SF_SECURITY_TOKEN"
    )
