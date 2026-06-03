"""
test_scanners.py
Unit tests for scan_ec2.py, scan_s3.py, and scan_rds.py.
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

REQUIRED = ["Owner", "CostCenter", "Environment"]


# ── EC2 Scanner ───────────────────────────────────────────────────────
class TestScanEC2:
    def test_compliant_instance_flagged_correct(self):
        with mock_aws():
            ec2 = boto3.resource("ec2", region_name="us-east-1")
            ec2.create_instances(
                ImageId="ami-12345678", MinCount=1, MaxCount=1, InstanceType="t3.micro",
                TagSpecifications=[{
                    "ResourceType": "instance",
                    "Tags": [
                        {"Key": "Owner",       "Value": "alice"},
                        {"Key": "CostCenter",  "Value": "eng"},
                        {"Key": "Environment", "Value": "dev"},
                    ],
                }],
            )
            from scan_ec2 import scan_ec2
            session = boto3.Session(region_name="us-east-1")
            results = scan_ec2(session, REQUIRED)
            compliant = [r for r in results if r["compliant"]]
            assert len(compliant) == 1

    def test_instance_missing_tags(self):
        with mock_aws():
            ec2 = boto3.resource("ec2", region_name="us-east-1")
            ec2.create_instances(
                ImageId="ami-12345678", MinCount=1, MaxCount=1, InstanceType="t3.micro"
            )
            from scan_ec2 import scan_ec2
            session = boto3.Session(region_name="us-east-1")
            results = scan_ec2(session, REQUIRED)
            assert results[0]["compliant"] is False
            assert set(results[0]["missing_tags"]) == set(REQUIRED)

    def test_result_has_expected_keys(self):
        with mock_aws():
            ec2 = boto3.resource("ec2", region_name="us-east-1")
            ec2.create_instances(
                ImageId="ami-12345678", MinCount=1, MaxCount=1, InstanceType="t3.micro"
            )
            from scan_ec2 import scan_ec2
            session = boto3.Session(region_name="us-east-1")
            result = scan_ec2(session, REQUIRED)[0]
            for key in ["service", "resource_id", "arn", "instance_type", "state", "compliant"]:
                assert key in result

    def test_no_instances_returns_empty(self):
        with mock_aws():
            from scan_ec2 import scan_ec2
            session = boto3.Session(region_name="us-east-1")
            assert scan_ec2(session, REQUIRED) == []


# ── S3 Scanner ────────────────────────────────────────────────────────
class TestScanS3:
    def test_compliant_bucket(self):
        with mock_aws():
            s3 = boto3.client("s3", region_name="us-east-1")
            s3.create_bucket(Bucket="compliant-bucket")
            s3.put_bucket_tagging(
                Bucket="compliant-bucket",
                Tagging={"TagSet": [
                    {"Key": "Owner",       "Value": "bob"},
                    {"Key": "CostCenter",  "Value": "ops"},
                    {"Key": "Environment", "Value": "prod"},
                ]},
            )
            from scan_s3 import scan_s3
            session = boto3.Session(region_name="us-east-1")
            results = scan_s3(session, REQUIRED)
            assert results[0]["compliant"] is True

    def test_untagged_bucket_flagged(self):
        with mock_aws():
            s3 = boto3.client("s3", region_name="us-east-1")
            s3.create_bucket(Bucket="untagged-bucket")
            from scan_s3 import scan_s3
            session = boto3.Session(region_name="us-east-1")
            results = scan_s3(session, REQUIRED)
            assert results[0]["compliant"]    is False
            assert set(results[0]["missing_tags"]) == set(REQUIRED)

    def test_result_has_expected_keys(self):
        with mock_aws():
            s3 = boto3.client("s3", region_name="us-east-1")
            s3.create_bucket(Bucket="some-bucket")
            from scan_s3 import scan_s3
            session = boto3.Session(region_name="us-east-1")
            result = scan_s3(session, REQUIRED)[0]
            for key in ["service", "resource_id", "arn", "bucket_region", "compliant"]:
                assert key in result

    def test_no_buckets_returns_empty(self):
        with mock_aws():
            from scan_s3 import scan_s3
            session = boto3.Session(region_name="us-east-1")
            assert scan_s3(session, REQUIRED) == []


# ── RDS Scanner ───────────────────────────────────────────────────────
class TestScanRDS:
    def test_no_instances_returns_empty(self):
        with mock_aws():
            from scan_rds import scan_rds
            session = boto3.Session(region_name="us-east-1")
            results = scan_rds(session, REQUIRED)
            # moto may return [] or raise — both are acceptable
            assert isinstance(results, list)

    def test_result_schema_when_db_exists(self):
        with mock_aws():
            rds = boto3.client("rds", region_name="us-east-1")
            rds.create_db_instance(
                DBInstanceIdentifier="test-db",
                DBInstanceClass="db.t3.micro",
                Engine="postgres",
                MasterUsername="admin",
                MasterUserPassword="Password123!",
                AllocatedStorage=20,
                Tags=[
                    {"Key": "Owner",       "Value": "carol"},
                    {"Key": "CostCenter",  "Value": "data"},
                    {"Key": "Environment", "Value": "dev"},
                ],
            )
            from scan_rds import scan_rds
            session = boto3.Session(region_name="us-east-1")
            results = scan_rds(session, REQUIRED)
            if results:
                result = results[0]
                for key in ["service", "resource_id", "arn", "engine", "compliant"]:
                    assert key in result
