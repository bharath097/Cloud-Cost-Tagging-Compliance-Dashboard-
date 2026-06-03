"""
scan_rds.py — Scans RDS DB instances (and clusters) for tag compliance.

Paginates through all RDS instances in the region, evaluates tags
against the required set, and returns resource records for the report.
"""

import logging

import boto3
from botocore.exceptions import ClientError

from common import evaluate_tags, tags_list_to_dict

logger = logging.getLogger(__name__)


def scan_rds(session: boto3.Session, required_tags: list[str]) -> list[dict]:
    """
    Return a list of resource dicts, one per RDS DB instance found.

    Each dict contains:
      service, resource_type, resource_id, resource_name,
      region, arn, existing_tags, compliant, missing_tags,
      present_tags, extra_tags, engine, instance_class,
      multi_az, status
    """
    rds     = session.client("rds")
    region  = session.region_name
    results = []

    # ── DB Instances ──────────────────────────────────────────────────
    try:
        paginator = rds.get_paginator("describe_db_instances")
        for page in paginator.paginate():
            for db in page.get("DBInstances", []):
                db_id       = db["DBInstanceIdentifier"]
                db_arn      = db["DBInstanceArn"]
                engine      = db.get("Engine", "unknown")
                inst_class  = db.get("DBInstanceClass", "unknown")
                multi_az    = db.get("MultiAZ", False)
                status      = db.get("DBInstanceStatus", "unknown")

                # RDS returns tags directly on describe in newer API versions
                raw_tags     = db.get("TagList") or []
                existing     = tags_list_to_dict(raw_tags)

                # Fallback: fetch tags via list_tags_for_resource
                if not existing:
                    try:
                        resp     = rds.list_tags_for_resource(ResourceName=db_arn)
                        existing = tags_list_to_dict(resp.get("TagList", []))
                    except ClientError as exc:
                        logger.warning("Could not fetch tags for %s: %s", db_arn, exc)

                tag_eval = evaluate_tags(existing, required_tags)

                results.append({
                    "service":        "RDS",
                    "resource_type":  "db_instance",
                    "resource_id":    db_id,
                    "resource_name":  db_id,
                    "region":         region,
                    "arn":            db_arn,
                    "existing_tags":  existing,
                    "compliant":      tag_eval["compliant"],
                    "missing_tags":   tag_eval["missing_tags"],
                    "present_tags":   tag_eval["present_tags"],
                    "extra_tags":     tag_eval["extra_tags"],
                    # RDS-specific metadata
                    "engine":         engine,
                    "instance_class": inst_class,
                    "multi_az":       multi_az,
                    "status":         status,
                })

    except ClientError as exc:
        logger.error("RDS describe_db_instances failed: %s", exc)

    # ── Aurora Clusters (optional, logged separately) ─────────────────
    try:
        paginator = rds.get_paginator("describe_db_clusters")
        for page in paginator.paginate():
            for cluster in page.get("DBClusters", []):
                cluster_id  = cluster["DBClusterIdentifier"]
                cluster_arn = cluster["DBClusterArn"]
                engine      = cluster.get("Engine", "unknown")
                status      = cluster.get("Status", "unknown")

                raw_tags  = cluster.get("TagList") or []
                existing  = tags_list_to_dict(raw_tags)
                if not existing:
                    try:
                        resp     = rds.list_tags_for_resource(ResourceName=cluster_arn)
                        existing = tags_list_to_dict(resp.get("TagList", []))
                    except ClientError:
                        pass

                tag_eval = evaluate_tags(existing, required_tags)

                results.append({
                    "service":        "RDS",
                    "resource_type":  "db_cluster",
                    "resource_id":    cluster_id,
                    "resource_name":  cluster_id,
                    "region":         session.region_name,
                    "arn":            cluster_arn,
                    "existing_tags":  existing,
                    "compliant":      tag_eval["compliant"],
                    "missing_tags":   tag_eval["missing_tags"],
                    "present_tags":   tag_eval["present_tags"],
                    "extra_tags":     tag_eval["extra_tags"],
                    "engine":         engine,
                    "instance_class": "cluster",
                    "multi_az":       cluster.get("MultiAZ", False),
                    "status":         status,
                })

    except ClientError as exc:
        # Not all accounts use RDS clusters — log and continue
        logger.info("RDS describe_db_clusters: %s (may be normal if no clusters exist)", exc)

    logger.info("RDS scan complete: %d resources found", len(results))
    return results
