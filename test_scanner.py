"""
test_scanner.py
Unit tests for scanner.py (the Lambda entry point).
Uses moto to mock AWS; no real credentials needed.
"""

import gzip
import json
import os
import pytest
import boto3
from moto import mock_aws
from unittest.mock import patch

os.environ.setdefault("AWS_DEFAULT_REGION", "us-east-1")
os.environ.setdefault("AWS_ACCESS_KEY_ID", "testing")
os.environ.setdefault("AWS_SECRET_ACCESS_KEY", "testing")
os.environ.setdefault("AWS_SECURITY_TOKEN", "testing")
os.environ.setdefault("AWS_SESSION_TOKEN", "testing")
os.environ["REQUIRED_TAGS"] = "Owner,CostCenter,Environment"
os.environ["AUTO_REMEDIATE"] = "false"
os.environ["DEFAULT_TAGS"]   = '{"Owner":"unset","CostCenter":"unset","Environment":"unset"}'


BUCKET = "test-report-bucket-123"


@pytest.fixture
def aws_setup():
    """Create the S3 bucket and a couple of EC2 instances for scanning."""
    with mock_aws():
        # S3 bucket
        s3 = boto3.client("s3", region_name="us-east-1")
        s3.create_bucket(Bucket=BUCKET)

        # EC2: one compliant, one missing tags
        ec2 = boto3.resource("ec2", region_name="us-east-1")
        ec2.create_instances(
            ImageId="ami-12345678",
            MinCount=1, MaxCount=1,
            InstanceType="t3.micro",
            TagSpecifications=[{
                "ResourceType": "instance",
                "Tags": [
                    {"Key": "Owner",       "Value": "alice"},
                    {"Key": "CostCenter",  "Value": "eng"},
                    {"Key": "Environment", "Value": "dev"},
                    {"Key": "Name",        "Value": "compliant-box"},
                ],
            }],
        )
        ec2.create_instances(
            ImageId="ami-12345678",
            MinCount=1, MaxCount=1,
            InstanceType="t3.micro",
        )

        yield


class TestScannerHandler:
    def test_returns_200(self, aws_setup):
        os.environ["REPORT_BUCKET"] = BUCKET
        with mock_aws():
            from scanner import handler
            result = handler({}, None)
            assert result["statusCode"] == 200

    def test_summary_in_response(self, aws_setup):
        os.environ["REPORT_BUCKET"] = BUCKET
        with mock_aws():
            from scanner import handler
            result = handler({}, None)
            body = json.loads(result["body"])
            assert "total_resources"       in body
            assert "compliant_resources"   in body
            assert "non_compliant_resources" in body
            assert "compliance_percentage" in body

    def test_report_written_to_s3(self, aws_setup):
        os.environ["REPORT_BUCKET"] = BUCKET
        with mock_aws():
            from scanner import handler
            handler({}, None)
            s3 = boto3.client("s3", region_name="us-east-1")
            # latest.json pointer should exist
            obj = s3.get_object(Bucket=BUCKET, Key="reports/latest.json")
            content = gzip.decompress(obj["Body"].read())
            report  = json.loads(content)
            assert report["schema_version"] == "1.0"
            assert "summary" in report
            assert "resources" in report

    def test_report_contains_ec2_resources(self, aws_setup):
        os.environ["REPORT_BUCKET"] = BUCKET
        with mock_aws():
            from scanner import handler
            handler({}, None)
            s3 = boto3.client("s3", region_name="us-east-1")
            obj     = s3.get_object(Bucket=BUCKET, Key="reports/latest.json")
            report  = json.loads(gzip.decompress(obj["Body"].read()))
            ec2_res = [r for r in report["resources"] if r["service"] == "EC2"]
            assert len(ec2_res) >= 1

    def test_no_bucket_does_not_crash(self):
        os.environ["REPORT_BUCKET"] = ""
        with mock_aws():
            from scanner import handler
            result = handler({}, None)
            assert result["statusCode"] == 200
        os.environ["REPORT_BUCKET"] = BUCKET
