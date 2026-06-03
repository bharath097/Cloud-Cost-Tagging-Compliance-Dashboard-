"""
test_common.py
Unit tests for common.py helpers.
"""

import gzip
import json
import os
from datetime import datetime, timezone

import boto3
import pytest
from moto import mock_aws

os.environ.setdefault("AWS_DEFAULT_REGION", "us-east-1")
os.environ.setdefault("AWS_ACCESS_KEY_ID", "testing")
os.environ.setdefault("AWS_SECRET_ACCESS_KEY", "testing")
os.environ.setdefault("AWS_SECURITY_TOKEN", "testing")
os.environ.setdefault("AWS_SESSION_TOKEN", "testing")

from common import evaluate_tags, build_report, pct, slugify_date, tags_list_to_dict


class TestEvaluateTags:
    def test_fully_compliant(self):
        result = evaluate_tags(
            {"Owner": "alice", "CostCenter": "eng", "Environment": "dev"},
            ["Owner", "CostCenter", "Environment"],
        )
        assert result["compliant"]     is True
        assert result["missing_tags"]  == []
        assert set(result["present_tags"]) == {"Owner", "CostCenter", "Environment"}

    def test_missing_one_tag(self):
        result = evaluate_tags(
            {"Owner": "alice"},
            ["Owner", "CostCenter", "Environment"],
        )
        assert result["compliant"]     is False
        assert set(result["missing_tags"]) == {"CostCenter", "Environment"}

    def test_empty_value_counts_as_missing(self):
        result = evaluate_tags(
            {"Owner": "alice", "CostCenter": "   "},
            ["Owner", "CostCenter"],
        )
        assert result["compliant"]     is False
        assert "CostCenter" in result["missing_tags"]

    def test_no_tags_all_missing(self):
        result = evaluate_tags({}, ["Owner", "CostCenter"])
        assert result["compliant"]     is False
        assert set(result["missing_tags"]) == {"Owner", "CostCenter"}

    def test_extra_tags_captured(self):
        result = evaluate_tags(
            {"Owner": "alice", "Name": "my-server"},
            ["Owner"],
        )
        assert result["extra_tags"] == {"Name": "my-server"}

    def test_no_required_tags_is_compliant(self):
        result = evaluate_tags({"Owner": "alice"}, [])
        assert result["compliant"] is True


class TestBuildReport:
    def _sample_resources(self):
        return [
            {"service": "EC2", "resource_id": "i-001", "compliant": True,  "missing_tags": [], "present_tags": ["Owner"]},
            {"service": "EC2", "resource_id": "i-002", "compliant": False, "missing_tags": ["Owner"], "present_tags": []},
            {"service": "S3",  "resource_id": "my-bucket", "compliant": True, "missing_tags": [], "present_tags": ["Owner"]},
        ]

    def test_report_has_required_keys(self):
        report = build_report(
            run_time       = datetime(2024, 3, 15, 10, 0, 0, tzinfo=timezone.utc),
            region         = "us-east-1",
            required_tags  = ["Owner"],
            resources      = self._sample_resources(),
            remediation_log= [],
        )
        assert "schema_version"  in report
        assert "generated_at"    in report
        assert "summary"         in report
        assert "resources"       in report
        assert "remediation_log" in report

    def test_summary_counts_correct(self):
        report = build_report(
            run_time       = datetime.now(timezone.utc),
            region         = "us-east-1",
            required_tags  = ["Owner"],
            resources      = self._sample_resources(),
            remediation_log= [],
        )
        assert report["summary"]["total_resources"]         == 3
        assert report["summary"]["compliant_resources"]     == 2
        assert report["summary"]["non_compliant_resources"] == 1

    def test_compliance_percentage(self):
        report = build_report(
            run_time=datetime.now(timezone.utc), region="us-east-1",
            required_tags=["Owner"], resources=self._sample_resources(),
            remediation_log=[],
        )
        assert report["summary"]["compliance_percentage"] == pytest.approx(66.7, abs=0.1)

    def test_by_service_breakdown(self):
        report = build_report(
            run_time=datetime.now(timezone.utc), region="us-east-1",
            required_tags=["Owner"], resources=self._sample_resources(),
            remediation_log=[],
        )
        by_svc = report["summary"]["by_service"]
        assert by_svc["EC2"]["total"]      == 2
        assert by_svc["EC2"]["compliant"]  == 1
        assert by_svc["S3"]["total"]       == 1
        assert by_svc["S3"]["compliant"]   == 1

    def test_empty_resources(self):
        report = build_report(
            run_time=datetime.now(timezone.utc), region="us-east-1",
            required_tags=["Owner"], resources=[], remediation_log=[],
        )
        assert report["summary"]["total_resources"]       == 0
        assert report["summary"]["compliance_percentage"] == 0.0


class TestUtilities:
    def test_pct_normal(self):
        assert pct(1, 4) == 25.0

    def test_pct_zero_denominator(self):
        assert pct(0, 0) == 0.0

    def test_pct_full(self):
        assert pct(3, 3) == 100.0

    def test_slugify_date(self):
        dt = datetime(2024, 3, 15, 10, 30, 0, tzinfo=timezone.utc)
        assert slugify_date(dt) == "20240315T103000Z"

    def test_tags_list_to_dict(self):
        tags = [{"Key": "Owner", "Value": "alice"}, {"Key": "Env", "Value": "prod"}]
        assert tags_list_to_dict(tags) == {"Owner": "alice", "Env": "prod"}

    def test_tags_list_to_dict_empty(self):
        assert tags_list_to_dict([]) == {}
        assert tags_list_to_dict(None) == {}


class TestPutReportToS3:
    def test_writes_dated_and_latest(self):
        with mock_aws():
            s3 = boto3.client("s3", region_name="us-east-1")
            s3.create_bucket(Bucket="test-bucket")

            session = boto3.Session(region_name="us-east-1")
            from common import put_report_to_s3
            put_report_to_s3(session, "test-bucket", "reports/2024/03/15/scan.json", {"test": True})

            # dated key
            obj = s3.get_object(Bucket="test-bucket", Key="reports/2024/03/15/scan.json")
            data = json.loads(gzip.decompress(obj["Body"].read()))
            assert data == {"test": True}

            # latest pointer
            latest = s3.get_object(Bucket="test-bucket", Key="reports/latest.json")
            assert json.loads(gzip.decompress(latest["Body"].read())) == {"test": True}
