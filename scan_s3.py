"""
scan_s3.py — Scans S3 buckets for tag compliance.

Lists all buckets in the account, fetches tags for each one, and
evaluates compliance against the required tag set.

Note: S3 is a global service but bucket tags are per-bucket.
The scanner runs once per Lambda invocation (regardless of region)
but records the bucket's home region in each resource record.
"""

import logging

import boto3
from botocore.exceptions import ClientError

from common import evaluate_tags, tags_list_to_dict

logger = logging.getLogger(__name__)


def _get_bucket_region(s3_client, bucket_name: str) -> str:
    """Return the AWS region a bucket is located in."""
    try:
        resp = s3_client.get_bucket_location(Bucket=bucket_name)
        # us-east-1 returns None from get_bucket_location
        return resp.get("LocationConstraint") or "us-east-1"
    except ClientError:
        return "unknown"


def _get_bucket_tags(s3_client, bucket_name: str) -> dict:
    """Return the tag dict for a bucket, or {} if no tags / access denied."""
    try:
        resp = s3_client.get_bucket_tagging(Bucket=bucket_name)
        return tags_list_to_dict(resp.get("TagSet", []))
    except ClientError as exc:
        code = exc.response["Error"]["Code"]
        if code == "NoSuchTagSet":
            return {}
        if code in ("AccessDenied", "NoSuchBucket"):
            logger.warning("Cannot read tags for bucket %s: %s", bucket_name, code)
            return {}
        raise


def scan_s3(session: boto3.Session, required_tags: list[str]) -> list[dict]:
    """
    Return a list of resource dicts, one per S3 bucket found.

    Each dict contains:
      service, resource_type, resource_id, resource_name,
      region, arn, existing_tags, compliant, missing_tags,
      present_tags, extra_tags, bucket_region
    """
    s3      = session.client("s3")
    results = []

    try:
        buckets = s3.list_buckets().get("Buckets", [])
    except ClientError as exc:
        logger.error("S3 list_buckets failed: %s", exc)
        return []

    for bucket in buckets:
        bucket_name   = bucket["Name"]
        creation_date = bucket.get("CreationDate")

        existing     = _get_bucket_tags(s3, bucket_name)
        tag_eval     = evaluate_tags(existing, required_tags)
        bucket_region = _get_bucket_region(s3, bucket_name)

        arn = f"arn:aws:s3:::{bucket_name}"

        results.append({
            "service":        "S3",
            "resource_type":  "bucket",
            "resource_id":    bucket_name,
            "resource_name":  bucket_name,
            "region":         bucket_region,
            "arn":            arn,
            "existing_tags":  existing,
            "compliant":      tag_eval["compliant"],
            "missing_tags":   tag_eval["missing_tags"],
            "present_tags":   tag_eval["present_tags"],
            "extra_tags":     tag_eval["extra_tags"],
            # S3-specific metadata
            "bucket_region":  bucket_region,
            "creation_date":  str(creation_date) if creation_date else None,
        })

    logger.info("S3 scan complete: %d buckets found", len(results))
    return results
