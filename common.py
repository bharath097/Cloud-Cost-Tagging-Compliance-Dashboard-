"""
common.py — Shared helpers used by all scanner and remediation modules.

Provides:
  build_report()       Build the full compliance report dict.
  put_report_to_s3()   Write a report dict as gzip-compressed JSON to S3.
  evaluate_tags()      Check a resource's tags against the required set.
  slugify_date()       Format a datetime as a safe S3 key segment.
  pct()                Compute integer percentage safely (no ZeroDivisionError).
"""

import gzip
import json
import logging
from datetime import datetime

import boto3
from botocore.exceptions import ClientError

logger = logging.getLogger(__name__)


# ── Tag evaluation ────────────────────────────────────────────────────
def evaluate_tags(
    existing_tags: dict[str, str],
    required_keys: list[str],
) -> dict:
    """
    Compare existing_tags against required_keys.

    Returns:
      {
        "compliant":     bool,
        "missing_tags":  list[str],   # required keys absent or blank
        "present_tags":  list[str],   # required keys present with non-empty value
        "extra_tags":    dict,        # all other tags on the resource
      }
    """
    missing = []
    present = []

    for key in required_keys:
        val = existing_tags.get(key, "").strip()
        if val:
            present.append(key)
        else:
            missing.append(key)

    extra = {k: v for k, v in existing_tags.items() if k not in required_keys}

    return {
        "compliant":    len(missing) == 0,
        "missing_tags": missing,
        "present_tags": present,
        "extra_tags":   extra,
    }


# ── Report builder ────────────────────────────────────────────────────
def build_report(
    run_time:        datetime,
    region:          str,
    required_tags:   list[str],
    resources:       list[dict],
    remediation_log: list[dict],
) -> dict:
    """Assemble the full compliance report."""
    total      = len(resources)
    compliant  = sum(1 for r in resources if r["compliant"])
    non_comp   = total - compliant

    by_service: dict[str, dict] = {}
    for r in resources:
        svc = r["service"]
        if svc not in by_service:
            by_service[svc] = {"total": 0, "compliant": 0, "non_compliant": 0}
        by_service[svc]["total"] += 1
        if r["compliant"]:
            by_service[svc]["compliant"] += 1
        else:
            by_service[svc]["non_compliant"] += 1

    for svc, stats in by_service.items():
        stats["compliance_percentage"] = pct(stats["compliant"], stats["total"])

    return {
        "schema_version":  "1.0",
        "generated_at":    run_time.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "region":          region,
        "required_tags":   required_tags,
        "summary": {
            "total_resources":       total,
            "compliant_resources":   compliant,
            "non_compliant_resources": non_comp,
            "compliance_percentage": pct(compliant, total),
            "by_service":            by_service,
        },
        "resources":        resources,
        "remediation_log":  remediation_log,
    }


# ── S3 writer ─────────────────────────────────────────────────────────
def put_report_to_s3(
    session: boto3.Session,
    bucket:  str,
    key:     str,
    report:  dict,
) -> None:
    """
    Serialize report to JSON, gzip-compress it, and PUT to S3.
    Also writes/updates a 'latest.json' pointer in the same prefix.
    """
    s3 = session.client("s3")
    payload     = json.dumps(report, indent=2, default=str).encode("utf-8")
    compressed  = gzip.compress(payload)

    common_put_args = dict(
        Body        = compressed,
        ContentType = "application/json",
        ContentEncoding = "gzip",
    )

    # Dated report
    try:
        s3.put_object(Bucket=bucket, Key=key, **common_put_args)
        logger.info("Wrote dated report: s3://%s/%s (%d bytes compressed)", bucket, key, len(compressed))
    except ClientError as exc:
        logger.error("Failed to write report to S3: %s", exc)
        raise

    # Latest pointer (easy for QuickSight / downstream consumers)
    latest_key = "reports/latest.json"
    try:
        s3.put_object(Bucket=bucket, Key=latest_key, **common_put_args)
        logger.info("Updated latest pointer: s3://%s/%s", bucket, latest_key)
    except ClientError as exc:
        logger.warning("Could not update latest pointer: %s", exc)


# ── Utilities ─────────────────────────────────────────────────────────
def pct(numerator: int, denominator: int) -> float:
    """Return percentage rounded to 1 decimal place, or 0.0 if denominator is 0."""
    if denominator == 0:
        return 0.0
    return round(numerator / denominator * 100, 1)


def slugify_date(dt: datetime) -> str:
    """Return a filesystem-safe timestamp string, e.g. '20240315T103000Z'."""
    return dt.strftime("%Y%m%dT%H%M%SZ")


def tags_list_to_dict(tags: list[dict]) -> dict[str, str]:
    """Convert AWS-style [{"Key": "k", "Value": "v"}, ...] to a plain dict."""
    if not tags:
        return {}
    return {t["Key"]: t["Value"] for t in tags}
