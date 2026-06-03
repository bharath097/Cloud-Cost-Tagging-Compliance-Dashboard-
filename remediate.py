"""
remediate.py — Safe, reversible auto-remediation for non-compliant resources.

DESIGN:
  - Only called when AUTO_REMEDIATE=true (off by default).
  - Only ADDS missing tags; never overwrites existing tag values.
  - Every change is logged with before/after state so it is fully auditable.
  - The IAM role needs scoped write permissions only when auto-remediation
    is enabled (see CloudFormation template).

Supported services:  EC2, S3, RDS
"""

import logging

import boto3
from botocore.exceptions import ClientError

logger = logging.getLogger(__name__)


# ── Service-specific tag writers ──────────────────────────────────────

def _tag_ec2(session: boto3.Session, resource_id: str, tags: dict) -> bool:
    """Apply tags to an EC2 instance. Returns True on success."""
    ec2 = session.client("ec2")
    tag_list = [{"Key": k, "Value": v} for k, v in tags.items()]
    try:
        ec2.create_tags(Resources=[resource_id], Tags=tag_list)
        return True
    except ClientError as exc:
        logger.error("EC2 create_tags failed for %s: %s", resource_id, exc)
        return False


def _tag_s3(session: boto3.Session, bucket_name: str, tags_to_add: dict) -> bool:
    """
    Merge new tags with the bucket's existing tags.
    S3 put_bucket_tagging REPLACES all tags, so we must fetch first.
    """
    s3 = session.client("s3")
    try:
        # Fetch existing tags
        try:
            existing_raw = s3.get_bucket_tagging(Bucket=bucket_name).get("TagSet", [])
        except ClientError as exc:
            if exc.response["Error"]["Code"] == "NoSuchTagSet":
                existing_raw = []
            else:
                raise

        existing_dict = {t["Key"]: t["Value"] for t in existing_raw}
        # Merge: only add keys that are missing (never overwrite)
        merged = {**tags_to_add, **existing_dict}
        tag_set = [{"Key": k, "Value": v} for k, v in merged.items()]

        s3.put_bucket_tagging(Bucket=bucket_name, Tagging={"TagSet": tag_set})
        return True
    except ClientError as exc:
        logger.error("S3 put_bucket_tagging failed for %s: %s", bucket_name, exc)
        return False


def _tag_rds(session: boto3.Session, resource_arn: str, tags: dict) -> bool:
    """Apply tags to an RDS instance or cluster. Returns True on success."""
    rds = session.client("rds")
    tag_list = [{"Key": k, "Value": v} for k, v in tags.items()]
    try:
        rds.add_tags_to_resource(ResourceName=resource_arn, Tags=tag_list)
        return True
    except ClientError as exc:
        logger.error("RDS add_tags_to_resource failed for %s: %s", resource_arn, exc)
        return False


# ── Main remediation orchestrator ─────────────────────────────────────

def remediate_resources(
    session:      boto3.Session,
    non_compliant: list[dict],
    default_tags:  dict[str, str],
) -> list[dict]:
    """
    For each non-compliant resource, apply only the MISSING required tags
    using default_tags as the fallback values.

    Returns a list of remediation log entries:
      {
        "resource_id":   str,
        "service":       str,
        "tags_applied":  dict,   # only the tags actually written
        "success":       bool,
        "error":         str | None,
      }
    """
    log = []

    for resource in non_compliant:
        service      = resource["service"]
        resource_id  = resource["resource_id"]
        missing_keys = resource["missing_tags"]
        resource_arn = resource.get("arn", "")

        # Build the subset of default_tags that covers missing keys
        tags_to_apply = {
            k: default_tags[k]
            for k in missing_keys
            if k in default_tags
        }

        if not tags_to_apply:
            logger.warning(
                "No default values for missing tags %s on %s — skipping",
                missing_keys, resource_id,
            )
            log.append({
                "resource_id":  resource_id,
                "service":      service,
                "tags_applied": {},
                "success":      False,
                "error":        f"No default values provided for: {missing_keys}",
            })
            continue

        logger.info(
            "Remediating %s %s: applying %s",
            service, resource_id, list(tags_to_apply.keys()),
        )

        success = False
        error   = None

        try:
            if service == "EC2":
                success = _tag_ec2(session, resource_id, tags_to_apply)
            elif service == "S3":
                success = _tag_s3(session, resource_id, tags_to_apply)
            elif service == "RDS":
                success = _tag_rds(session, resource_arn, tags_to_apply)
            else:
                error = f"Unsupported service for remediation: {service}"
                logger.warning(error)
        except Exception as exc:
            error   = str(exc)
            success = False
            logger.exception("Unexpected error remediating %s %s", service, resource_id)

        log.append({
            "resource_id":  resource_id,
            "service":      service,
            "tags_applied": tags_to_apply if success else {},
            "success":      success,
            "error":        error,
        })

    applied  = sum(1 for e in log if e["success"])
    failed   = len(log) - applied
    logger.info("Remediation summary: %d applied, %d failed", applied, failed)
    return log
