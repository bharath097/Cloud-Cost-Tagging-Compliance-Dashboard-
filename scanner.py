"""
scanner.py — Lambda handler (EventBridge scheduled trigger).

Scans EC2 instances, S3 buckets, and RDS instances across the
account for tag compliance, writes a structured JSON report to S3,
and optionally auto-remediates by applying missing required tags.

Environment variables (set by CloudFormation):
  REQUIRED_TAGS      Comma-separated list of tag keys that every resource must have.
                     e.g. "Owner,CostCenter,Environment,Project"
  REPORT_BUCKET      S3 bucket name to write compliance reports into.
  AUTO_REMEDIATE     "true" to apply default tags to non-compliant resources.
                     Requires write IAM permissions. Default: "false" (read-only).
  DEFAULT_TAGS       JSON string of fallback tag values applied during remediation.
                     e.g. '{"Owner":"unset","CostCenter":"unset"}'
  AWS_REGION         Set automatically by the Lambda runtime.
"""

import json
import logging
import os
from datetime import datetime, timezone

import boto3
from botocore.exceptions import ClientError

from common import (
    build_report,
    put_report_to_s3,
    slugify_date,
)
from scan_ec2 import scan_ec2
from scan_s3 import scan_s3
from scan_rds import scan_rds
from remediate import remediate_resources

logger = logging.getLogger()
logger.setLevel(logging.INFO)


def _required_tags() -> list[str]:
    raw = os.environ.get("REQUIRED_TAGS", "Owner,CostCenter,Environment,Project")
    return [t.strip() for t in raw.split(",") if t.strip()]


def _default_tags() -> dict:
    raw = os.environ.get("DEFAULT_TAGS", "{}")
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        logger.warning("DEFAULT_TAGS is not valid JSON — defaulting to empty dict")
        return {}


def handler(event: dict, context) -> dict:
    """Lambda entry point — triggered by EventBridge on a cron schedule."""
    run_time = datetime.now(timezone.utc)
    region   = os.environ.get("AWS_REGION", "us-east-1")
    bucket   = os.environ.get("REPORT_BUCKET", "")
    auto_fix = os.environ.get("AUTO_REMEDIATE", "false").lower() == "true"

    required_tags = _required_tags()
    default_tags  = _default_tags()

    logger.info(
        "Scan started | region=%s required_tags=%s auto_remediate=%s",
        region, required_tags, auto_fix,
    )

    session = boto3.Session(region_name=region)

    # ── Scan each service ─────────────────────────────────────────────
    ec2_results = scan_ec2(session, required_tags)
    s3_results  = scan_s3(session, required_tags)
    rds_results = scan_rds(session, required_tags)

    all_resources = ec2_results + s3_results + rds_results

    # ── Optional auto-remediation ─────────────────────────────────────
    remediation_log = []
    if auto_fix and default_tags:
        non_compliant = [r for r in all_resources if not r["compliant"]]
        remediation_log = remediate_resources(session, non_compliant, default_tags)
        logger.info("Remediation complete: %d resources updated", len(remediation_log))
    elif auto_fix and not default_tags:
        logger.warning("AUTO_REMEDIATE is true but DEFAULT_TAGS is empty — skipping remediation")

    # ── Build and persist report ──────────────────────────────────────
    report = build_report(
        run_time       = run_time,
        region         = region,
        required_tags  = required_tags,
        resources      = all_resources,
        remediation_log= remediation_log,
    )

    if bucket:
        date_slug = slugify_date(run_time)
        s3_key    = f"reports/{run_time.strftime('%Y/%m/%d')}/compliance-{date_slug}.json"
        put_report_to_s3(session, bucket, s3_key, report)
        logger.info("Report written to s3://%s/%s", bucket, s3_key)
    else:
        logger.warning("REPORT_BUCKET not set — report not persisted")

    summary = report["summary"]
    logger.info(
        "Scan complete | total=%d compliant=%d non_compliant=%d compliance_pct=%.1f%%",
        summary["total_resources"],
        summary["compliant_resources"],
        summary["non_compliant_resources"],
        summary["compliance_percentage"],
    )

    return {
        "statusCode": 200,
        "body": json.dumps(summary),
    }
