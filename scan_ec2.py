"""
scan_ec2.py — Scans EC2 instances for tag compliance.

Paginates through all running/stopped EC2 instances in the region,
evaluates each against the required tag set, and returns a list of
resource records suitable for inclusion in the compliance report.
"""

import logging

import boto3
from botocore.exceptions import ClientError

from common import evaluate_tags, tags_list_to_dict

logger = logging.getLogger(__name__)

# Only scan instances in these states (skip terminated/shutting-down)
SCANNABLE_STATES = {"running", "stopped", "pending", "stopping"}


def scan_ec2(session: boto3.Session, required_tags: list[str]) -> list[dict]:
    """
    Return a list of resource dicts, one per EC2 instance found.

    Each dict contains:
      service, resource_type, resource_id, resource_name,
      region, arn, existing_tags, compliant, missing_tags,
      present_tags, extra_tags, state, instance_type, launch_time
    """
    ec2    = session.client("ec2")
    region = session.region_name
    results = []

    paginator = ec2.get_paginator("describe_instances")
    pages     = paginator.paginate(
        Filters=[{"Name": "instance-state-name", "Values": list(SCANNABLE_STATES)}]
    )

    try:
        for page in pages:
            for reservation in page.get("Reservations", []):
                for instance in reservation.get("Instances", []):
                    instance_id   = instance["InstanceId"]
                    instance_type = instance.get("InstanceType", "unknown")
                    state         = instance["State"]["Name"]
                    launch_time   = instance.get("LaunchTime")
                    account_id    = instance.get("OwnerId") or reservation.get("OwnerId", "")

                    raw_tags     = instance.get("Tags") or []
                    existing     = tags_list_to_dict(raw_tags)
                    name         = existing.get("Name", "")
                    tag_eval     = evaluate_tags(existing, required_tags)

                    arn = (
                        f"arn:aws:ec2:{region}:{account_id}:instance/{instance_id}"
                    )

                    results.append({
                        "service":        "EC2",
                        "resource_type":  "instance",
                        "resource_id":    instance_id,
                        "resource_name":  name,
                        "region":         region,
                        "arn":            arn,
                        "existing_tags":  existing,
                        "compliant":      tag_eval["compliant"],
                        "missing_tags":   tag_eval["missing_tags"],
                        "present_tags":   tag_eval["present_tags"],
                        "extra_tags":     tag_eval["extra_tags"],
                        # EC2-specific metadata
                        "state":          state,
                        "instance_type":  instance_type,
                        "launch_time":    str(launch_time) if launch_time else None,
                    })

        logger.info("EC2 scan complete: %d instances found", len(results))

    except ClientError as exc:
        logger.error("EC2 scan failed: %s", exc)

    return results
