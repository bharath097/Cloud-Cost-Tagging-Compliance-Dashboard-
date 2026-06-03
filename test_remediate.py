"""
test_remediate.py
Unit tests for remediate.py — verifies tags are applied correctly
and that one user's resource cannot be tagged when it shouldn't be.
"""

import os
import boto3
import pytest
from moto import mock_aws

os.environ.setdefault("AWS_DEFAULT_REGION", "us-east-1")
os.environ.setdefault("AWS_ACCESS_KEY_ID", "testing")
os.environ.setdefault("AWS_SECRET_ACCESS_KEY", "testing")
os.environ.setdefault("AWS_SECURITY_TOKEN", "testing")
os.environ.setdefault("AWS_SESSION_TOKEN", "testing")

from remediate import remediate_resources


def make_resource(service, resource_id, missing, arn=""):
    return {
        "service":       service,
        "resource_id":   resource_id,
        "missing_tags":  missing,
        "arn":           arn or f"arn:aws:{service.lower()}:::test/{resource_id}",
    }


DEFAULT = {"Owner": "auto", "CostCenter": "auto", "Environment": "auto"}


# ── EC2 ───────────────────────────────────────────────────────────────
class TestRemediateEC2:
    def test_applies_missing_tags(self):
        with mock_aws():
            ec2 = boto3.resource("ec2", region_name="us-east-1")
            instance = ec2.create_instances(
                ImageId="ami-12345678", MinCount=1, MaxCount=1, InstanceType="t3.micro"
            )[0]

            session = boto3.Session(region_name="us-east-1")
            resource = make_resource("EC2", instance.id, ["Owner", "CostCenter"])
            log = remediate_resources(session, [resource], DEFAULT)

            assert log[0]["success"] is True
            assert set(log[0]["tags_applied"].keys()) == {"Owner", "CostCenter"}

            # Verify tags are actually on the instance
            instance.reload()
            tags = {t["Key"]: t["Value"] for t in (instance.tags or [])}
            assert tags["Owner"]      == "auto"
            assert tags["CostCenter"] == "auto"

    def test_does_not_overwrite_existing_tags(self):
        with mock_aws():
            ec2 = boto3.resource("ec2", region_name="us-east-1")
            instance = ec2.create_instances(
                ImageId="ami-12345678", MinCount=1, MaxCount=1, InstanceType="t3.micro",
                TagSpecifications=[{
                    "ResourceType": "instance",
                    "Tags": [{"Key": "Owner", "Value": "original-owner"}],
                }],
            )[0]

            session = boto3.Session(region_name="us-east-1")
            # Only CostCenter is missing; Owner already set
            resource = make_resource("EC2", instance.id, ["CostCenter"])
            remediate_resources(session, [resource], DEFAULT)

            instance.reload()
            tags = {t["Key"]: t["Value"] for t in (instance.tags or [])}
            assert tags["Owner"] == "original-owner"   # not overwritten


# ── S3 ────────────────────────────────────────────────────────────────
class TestRemediateS3:
    def test_applies_missing_tags_to_bucket(self):
        with mock_aws():
            s3 = boto3.client("s3", region_name="us-east-1")
            s3.create_bucket(Bucket="my-test-bucket")

            session = boto3.Session(region_name="us-east-1")
            resource = make_resource("S3", "my-test-bucket", ["Owner", "Environment"])
            log = remediate_resources(session, [resource], DEFAULT)

            assert log[0]["success"] is True
            tags_resp = s3.get_bucket_tagging(Bucket="my-test-bucket")
            tags = {t["Key"]: t["Value"] for t in tags_resp["TagSet"]}
            assert tags["Owner"]       == "auto"
            assert tags["Environment"] == "auto"

    def test_preserves_existing_bucket_tags(self):
        with mock_aws():
            s3 = boto3.client("s3", region_name="us-east-1")
            s3.create_bucket(Bucket="existing-tags-bucket")
            s3.put_bucket_tagging(
                Bucket="existing-tags-bucket",
                Tagging={"TagSet": [{"Key": "Owner", "Value": "original"}]},
            )

            session = boto3.Session(region_name="us-east-1")
            resource = make_resource("S3", "existing-tags-bucket", ["CostCenter"])
            remediate_resources(session, [resource], DEFAULT)

            tags_resp = s3.get_bucket_tagging(Bucket="existing-tags-bucket")
            tags = {t["Key"]: t["Value"] for t in tags_resp["TagSet"]}
            assert tags["Owner"] == "original"   # preserved


# ── Edge cases ────────────────────────────────────────────────────────
class TestRemediateEdgeCases:
    def test_no_default_for_missing_key_logs_failure(self):
        with mock_aws():
            session  = boto3.Session(region_name="us-east-1")
            resource = make_resource("EC2", "i-phantom", ["MysteryTag"])
            log = remediate_resources(session, [resource], DEFAULT)
            assert log[0]["success"]      is False
            assert log[0]["tags_applied"] == {}

    def test_unsupported_service_logs_failure(self):
        with mock_aws():
            session  = boto3.Session(region_name="us-east-1")
            resource = make_resource("EKS", "my-cluster", ["Owner"])
            log = remediate_resources(session, [resource], DEFAULT)
            assert log[0]["success"] is False

    def test_empty_non_compliant_list(self):
        with mock_aws():
            session = boto3.Session(region_name="us-east-1")
            log = remediate_resources(session, [], DEFAULT)
            assert log == []
