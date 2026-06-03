# Cloud Cost & Tagging Compliance Dashboard

An automated governance tool that scans AWS accounts daily for untagged or non-compliant resources, writes structured JSON reports to S3, and surfaces trends through a CloudWatch dashboard. Includes safe, reversible auto-remediation and deploys as a single CloudFormation stack.

---

## Architecture

```
EventBridge (cron)
      │  fires daily at 06:00 UTC
      ▼
┌─────────────────────────────────────────────────────┐
│              scanner Lambda (Python 3.12)            │
│                                                      │
│  scan_ec2.py ──────────────┐                         │
│  scan_s3.py  ──────────────┼──▶ build_report()       │
│  scan_rds.py ──────────────┘       │                 │
│                                    ▼                 │
│  remediate.py  ◀── AUTO_REMEDIATE=true (optional)    │
└────────────────────────────────────────────────────┬─┘
                                                     │
                                    ┌────────────────▼──────────────┐
                                    │   S3 Report Bucket             │
                                    │   reports/YYYY/MM/DD/          │
                                    │   reports/latest.json          │
                                    └───────────────────────────────┘
                                                     │
                              ┌──────────────────────▼──────────────┐
                              │  CloudWatch Dashboard + Alarms       │
                              │  (invocations, errors, duration,     │
                              │   log insights panel)                │
                              └─────────────────────────────────────┘
```

**Read-only by default.** The Lambda role only has `Describe*`, `List*`, and `s3:PutObject` on the report bucket. Write tag permissions are only granted when `AutoRemediate=true`.

---

## Key Design Decisions

**Least-privilege IAM** — read-only by default. Write tag permissions (`ec2:CreateTags`, `s3:PutBucketTagging`, `rds:AddTagsToResource`) are only attached to the Lambda role when `AutoRemediate=true` is passed at deploy time.

**Safe, reversible remediation** — the remediation module only *adds* missing tags using configurable default values. It never overwrites existing tag values. Every change is recorded in the remediation log inside the report.

**Structured reports** — every scan writes a gzip-compressed JSON report to a dated S3 key (`reports/YYYY/MM/DD/compliance-<timestamp>.json`) and updates `reports/latest.json` for easy downstream consumption.

**One-command deployment** — the full stack (Lambda, IAM roles, S3 bucket, EventBridge rule, CloudWatch dashboard and alarms) is packaged as a single CloudFormation template.

---

## Flat File Layout

All files in one folder — upload the whole folder to GitHub as-is.

| File | Purpose |
|---|---|
| `scanner.py` | Lambda entry point — orchestrates scan, report, remediation |
| `common.py` | Shared helpers: `evaluate_tags()`, `build_report()`, `put_report_to_s3()` |
| `scan_ec2.py` | EC2 instance tag scanner |
| `scan_s3.py` | S3 bucket tag scanner |
| `scan_rds.py` | RDS instance and cluster tag scanner |
| `remediate.py` | Safe auto-remediation — adds missing tags, never overwrites |
| `cloudformation.yaml` | Full IaC stack — Lambda, IAM, S3, EventBridge, CloudWatch |
| `deploy.sh` | Helper script: packages zip + deploys/updates the stack |
| `cicd.yml` | GitHub Actions: lint → test → CFN validate → deploy |
| `test_common.py` | Tests for shared helpers (evaluate_tags, build_report, S3 write) |
| `test_scanners.py` | Tests for EC2, S3, RDS scanners |
| `test_remediate.py` | Tests for auto-remediation (apply, preserve, edge cases) |
| `test_scanner.py` | Integration tests for the Lambda handler |
| `requirements.txt` | Runtime dependency (`boto3`) |
| `requirements-dev.txt` | Dev/test (`pytest`, `moto`, `flake8`) |

> **Note on the GitHub Actions workflow:** `cicd.yml` is in the root for easy viewing. Move it to `.github/workflows/cicd.yml` before pushing to GitHub.

---

## Prerequisites

- AWS account and credentials (`aws configure` or environment variables)
- Python 3.12
- AWS CLI v2

---

## Step 1 — Install dev dependencies and run tests

```bash
pip install -r requirements-dev.txt

# All tests — no AWS credentials needed (moto mocks everything)
pytest test_common.py test_scanners.py test_remediate.py test_scanner.py -v

# With coverage
pytest test_common.py test_scanners.py test_remediate.py test_scanner.py \
  --cov=. --cov-report=term-missing
```

---

## Step 2 — Deploy (one command)

```bash
chmod +x deploy.sh

# Deploy to dev with default settings
./deploy.sh

# Deploy to prod with email alerts
./deploy.sh --env prod --email you@example.com

# Deploy with auto-remediation enabled
./deploy.sh --env dev --remediate
```

The script:
1. Zips the six Python source files into `.build/lambda.zip`
2. Deploys (or updates) the CloudFormation stack
3. Updates the Lambda function code
4. Prints the stack outputs

After deploy you'll see:

```
--------------------------------------------------------------
|                       DescribeStacks                       |
+-------------------------+----------------------------------+
| ReportBucketName        | cost-tagging-dashboard-reports-123456789012 |
| ScannerFunctionName     | cost-tagging-dashboard-dev-scanner          |
| DashboardURL            | https://us-east-1.console.aws.amazon.com/...|
+-------------------------+----------------------------------+
```

---

## Step 3 — Trigger a manual scan

```bash
FUNCTION=$(aws cloudformation describe-stacks \
  --stack-name cost-tagging-dashboard-dev \
  --query "Stacks[0].Outputs[?OutputKey=='ScannerFunctionName'].OutputValue" \
  --output text)

aws lambda invoke \
  --function-name "$FUNCTION" \
  --log-type Tail \
  response.json \
  --query "LogResult" --output text | base64 -d

cat response.json
```

---

## Step 4 — Read the latest compliance report

```bash
BUCKET=$(aws cloudformation describe-stacks \
  --stack-name cost-tagging-dashboard-dev \
  --query "Stacks[0].Outputs[?OutputKey=='ReportBucketName'].OutputValue" \
  --output text)

aws s3 cp "s3://$BUCKET/reports/latest.json" - | gunzip | python3 -m json.tool | head -60
```

Sample report structure:

```json
{
  "schema_version": "1.0",
  "generated_at":   "2024-03-15T06:00:00Z",
  "region":         "us-east-1",
  "required_tags":  ["Owner", "CostCenter", "Environment", "Project"],
  "summary": {
    "total_resources":         42,
    "compliant_resources":     35,
    "non_compliant_resources":  7,
    "compliance_percentage":   83.3,
    "by_service": {
      "EC2": { "total": 20, "compliant": 18, "non_compliant": 2, "compliance_percentage": 90.0 },
      "S3":  { "total": 15, "compliant": 13, "non_compliant": 2, "compliance_percentage": 86.7 },
      "RDS": { "total":  7, "compliant":  4, "non_compliant": 3, "compliance_percentage": 57.1 }
    }
  },
  "resources": [
    {
      "service":       "EC2",
      "resource_type": "instance",
      "resource_id":   "i-0abc123def456",
      "resource_name": "web-server-01",
      "region":        "us-east-1",
      "arn":           "arn:aws:ec2:us-east-1:123456789012:instance/i-0abc123def456",
      "compliant":     false,
      "missing_tags":  ["CostCenter", "Project"],
      "present_tags":  ["Owner", "Environment"],
      "existing_tags": { "Owner": "alice", "Environment": "prod", "Name": "web-server-01" },
      "instance_type": "t3.medium",
      "state":         "running"
    }
  ],
  "remediation_log": []
}
```

---

## Configuration Parameters

All parameters are set at deploy time via CloudFormation (or `deploy.sh`).

| Parameter | Default | Description |
|---|---|---|
| `RequiredTags` | `Owner,CostCenter,Environment,Project` | Comma-separated list of tag keys every resource must have |
| `ScanSchedule` | `cron(0 6 * * ? *)` | EventBridge cron expression — daily at 06:00 UTC |
| `AutoRemediate` | `false` | Set `true` to apply `DefaultTags` to missing keys (adds write IAM) |
| `DefaultTags` | `{"Owner":"unset",...}` | JSON fallback tag values used during remediation |
| `AlarmEmail` | _(empty)_ | Email for CloudWatch alarm notifications |
| `LambdaMemoryMB` | `256` | Lambda memory allocation |
| `LambdaTimeoutSec` | `300` | Lambda timeout (5 minutes) |

---

## Auto-Remediation

When `AutoRemediate=true`, the Lambda will apply `DefaultTags` to any resource that is missing required tags.

**What it does:**
- Reads missing tag keys for each non-compliant resource
- Applies only the *missing* keys from `DefaultTags` — existing tag values are never overwritten
- Records every change in the `remediation_log` section of the report

**What it never does:**
- Overwrite an existing tag value
- Delete any existing tags
- Touch compliant resources

To enable on an existing stack:

```bash
./deploy.sh --env dev --remediate
```

To disable (revert to read-only):

```bash
./deploy.sh --env dev   # AutoRemediate defaults to false
```

---

## CI/CD Pipeline (GitHub Actions)

Move `cicd.yml` to `.github/workflows/cicd.yml`, then add these repository secrets:

| Secret | Description |
|---|---|
| `AWS_DEPLOY_ROLE_ARN` | IAM role ARN assumed via OIDC — needs CloudFormation, Lambda, IAM, S3 permissions |

Pipeline stages:

```
push / PR
    │
    ├── Lint & Test          flake8 + pytest with moto (no AWS needed)
    ├── CFN Validate         aws cloudformation validate-template
    └── Deploy               package zip → deploy stack → update Lambda code
```

---

## Tear Down

```bash
./deploy.sh --destroy --env dev
```

> Note: the S3 report bucket has versioning enabled. CloudFormation will fail to delete it if it contains objects. Empty the bucket first:
> ```bash
> aws s3 rm s3://BUCKET_NAME --recursive
> ```

---

## Extending to More Services

To add a new service (e.g., Lambda functions, ECS clusters):

1. Create a new scanner file following the same pattern as `scan_ec2.py` — a single `scan_<service>(session, required_tags)` function that returns a list of resource dicts.
2. Import and call it in `scanner.py` alongside the existing scanners.
3. Add the corresponding `Describe*` / `List*` IAM permissions to the `ReadResources` policy in `cloudformation.yaml`.
4. If remediation is needed, add a `_tag_<service>()` function in `remediate.py` and handle it in `remediate_resources()`.
5. Add tests following the patterns in `test_scanners.py`.

---

## License

MIT
