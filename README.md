# AWS Tagging Compliance Dashboard

An automated governance tool that scans an AWS account daily for untagged or
non-compliant resources, reports an overall compliance percentage against a
defined tagging policy, and surfaces trends in a QuickSight dashboard.

> Built as a personal project, inspired by real audit-prep and tag-governance
> work in a regulated financial environment, to practice Boto3 automation,
> event-driven Lambda, and safe, reversible remediation.

---

## What it does

1. **Inventories** EC2 instances, S3 buckets, and RDS instances.
2. **Evaluates** each resource against a required-tag policy
   (`Environment`, `Owner`, `CostCenter` by default).
3. **Reports** results to S3 as JSON (full detail) and CSV (one row per
   resource), partitioned by date.
4. **Visualizes** compliance trends over time in Amazon QuickSight.
5. **Optionally remediates** by applying a reversible `compliance-status =
   untagged-review` tag to flagged EC2 instances for human follow-up.

## Architecture

```
   ┌──────────────┐   schedule (rate(1 day))
   │ EventBridge  │ ─────────────────────────┐
   └──────────────┘                          ▼
                                   ┌────────────────────┐
                                   │   Lambda (Python)  │
                                   │   scanner.py       │
                                   │   handler.py       │
                                   └────────────────────┘
              read-only describe/list │        │ put report
            ┌──────────────┬──────────┘        ▼
            ▼              ▼            ┌────────────────┐
       ┌────────┐    ┌────────┐        │   S3 (reports) │
       │  EC2   │    │  RDS   │        │  json/ + csv/  │
       └────────┘    └────────┘        │  encrypted     │
       ┌────────┐                      └────────────────┘
       │   S3   │                              │
       └────────┘                              ▼
                                       ┌────────────────┐
                                       │   QuickSight   │
                                       │  (dashboard)   │
                                       └────────────────┘
```

## Key design decisions

- **Read-only by default** — the IAM role grants only `Describe*` / `List*` /
  `Get*BucketTagging` for the audit, plus scoped `s3:PutObject` to the one
  report bucket. The single write permission (`ec2:CreateTags`) is used only
  when auto-remediation is explicitly enabled.
- **Safe, reversible remediation** — instead of guessing real tag values, the
  tool only flags resources with a clearly named review tag, so nothing is
  silently "fixed" incorrectly. Easy to audit and undo.
- **Partitioned reports** — writing CSV under `year=/month=/day=` prefixes
  lets QuickSight (or Athena) read the history efficiently and chart trends.
- **Resilient scanning** — a failure in one service is logged and skipped so
  the rest of the scan still completes.
- **Policy as code** — the required-tag list lives in `scanner.py`, version
  controlled alongside the enforcement logic.

## Project layout

```
aws-tagging-compliance/
├── src/
│   ├── scanner.py          # core inventory + evaluation logic
│   └── handler.py          # Lambda entry point: scan -> report -> remediate
├── cloudformation/
│   └── template.yaml       # S3, IAM, Lambda, EventBridge schedule
├── tests/
│   └── test_scanner.py     # pytest + moto, fully offline
├── docs/
│   └── sample-report.json  # example output
├── deploy.sh               # package + deploy with one command
└── requirements*.txt
```

## Getting started

### Run the scan locally (read-only)

```bash
pip install -r requirements.txt
# Uses your default AWS credentials; only makes read calls.
python src/scanner.py
```

### Run tests (no AWS needed)

```bash
pip install -r requirements-dev.txt
pytest -v
```

### Deploy to AWS

```bash
./deploy.sh my-compliance-reports-bucket          # read-only mode
./deploy.sh my-compliance-reports-bucket true     # with auto-remediation
```

### Connect QuickSight

Point a new QuickSight dataset at `s3://<bucket>/reports/csv/` (a manifest
file is included in `docs/`), then build visuals on `compliant`,
`service`, and `generated_at` to track compliance percentage over time.

## Example output

```json
{
  "generated_at": "2026-05-22T09:00:04.118Z",
  "required_tags": ["Environment", "Owner", "CostCenter"],
  "total_resources": 14,
  "compliant_resources": 11,
  "compliance_pct": 78.6,
  "resources": [
    {
      "service": "ec2",
      "resource_id": "i-0abc123def4567890",
      "compliant": false,
      "missing_tags": ["CostCenter"]
    }
  ]
}
```

See [`docs/sample-report.json`](docs/sample-report.json) for the full example.

## License

MIT
