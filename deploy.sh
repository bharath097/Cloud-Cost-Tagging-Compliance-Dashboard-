#!/usr/bin/env bash
# deploy.sh
# Packages the Lambda source files into lambda.zip, deploys or updates
# the CloudFormation stack, then updates the Lambda function code.
#
# Usage:
#   ./deploy.sh                          # deploy to dev with defaults
#   ./deploy.sh --env prod               # deploy to prod
#   ./deploy.sh --env dev --remediate    # enable auto-remediation
#   ./deploy.sh --destroy                # tear down the stack

set -euo pipefail

# ── Defaults ──────────────────────────────────────────────────────────
STACK_NAME="cost-tagging-dashboard"
ENVIRONMENT="dev"
REGION="${AWS_DEFAULT_REGION:-us-east-1}"
REQUIRED_TAGS="Owner,CostCenter,Environment,Project"
AUTO_REMEDIATE="false"
DEFAULT_TAGS='{"Owner":"unset","CostCenter":"unset","Environment":"unset","Project":"unset"}'
ALARM_EMAIL=""
DESTROY=false

# ── Argument parsing ──────────────────────────────────────────────────
while [[ $# -gt 0 ]]; do
  case $1 in
    --env)          ENVIRONMENT="$2"; shift 2 ;;
    --region)       REGION="$2";      shift 2 ;;
    --tags)         REQUIRED_TAGS="$2"; shift 2 ;;
    --email)        ALARM_EMAIL="$2"; shift 2 ;;
    --remediate)    AUTO_REMEDIATE="true"; shift ;;
    --destroy)      DESTROY=true; shift ;;
    *) echo "Unknown argument: $1"; exit 1 ;;
  esac
done

echo "============================================"
echo "  Cost & Tagging Compliance Dashboard"
echo "  Stack:       ${STACK_NAME}-${ENVIRONMENT}"
echo "  Region:      ${REGION}"
echo "  Environment: ${ENVIRONMENT}"
echo "  Remediate:   ${AUTO_REMEDIATE}"
echo "============================================"
echo ""

# ── Destroy ───────────────────────────────────────────────────────────
if [[ "$DESTROY" == "true" ]]; then
  echo "Deleting stack ${STACK_NAME}-${ENVIRONMENT}..."
  aws cloudformation delete-stack \
    --stack-name "${STACK_NAME}-${ENVIRONMENT}" \
    --region "${REGION}"
  aws cloudformation wait stack-delete-complete \
    --stack-name "${STACK_NAME}-${ENVIRONMENT}" \
    --region "${REGION}"
  echo "Stack deleted."
  exit 0
fi

# ── Package Lambda zip ────────────────────────────────────────────────
echo "Packaging Lambda source..."
mkdir -p .build
rm -f .build/lambda.zip

zip -j .build/lambda.zip \
  scanner.py \
  common.py \
  scan_ec2.py \
  scan_s3.py \
  scan_rds.py \
  remediate.py

echo "  lambda.zip: $(du -sh .build/lambda.zip | cut -f1)"

# ── Deploy / update CloudFormation stack ─────────────────────────────
echo ""
echo "Deploying CloudFormation stack..."

PARAM_OVERRIDES=(
  "ProjectName=cost-tagging-dashboard"
  "Environment=${ENVIRONMENT}"
  "RequiredTags=${REQUIRED_TAGS}"
  "AutoRemediate=${AUTO_REMEDIATE}"
  "DefaultTags=${DEFAULT_TAGS}"
)
[[ -n "$ALARM_EMAIL" ]] && PARAM_OVERRIDES+=("AlarmEmail=${ALARM_EMAIL}")

aws cloudformation deploy \
  --template-file cloudformation.yaml \
  --stack-name "${STACK_NAME}-${ENVIRONMENT}" \
  --region "${REGION}" \
  --capabilities CAPABILITY_IAM CAPABILITY_NAMED_IAM \
  --parameter-overrides "${PARAM_OVERRIDES[@]}"

# ── Update Lambda code ────────────────────────────────────────────────
echo ""
echo "Updating Lambda function code..."

FUNCTION_NAME=$(aws cloudformation describe-stacks \
  --stack-name "${STACK_NAME}-${ENVIRONMENT}" \
  --region "${REGION}" \
  --query "Stacks[0].Outputs[?OutputKey=='ScannerFunctionName'].OutputValue" \
  --output text)

aws lambda update-function-code \
  --function-name "${FUNCTION_NAME}" \
  --zip-file fileb://.build/lambda.zip \
  --region "${REGION}" \
  --output json | python3 -c "import json,sys; d=json.load(sys.stdin); print(f'  Updated: {d[\"FunctionName\"]} ({d[\"CodeSize\"]} bytes)')"

aws lambda wait function-updated \
  --function-name "${FUNCTION_NAME}" \
  --region "${REGION}"

# ── Print outputs ─────────────────────────────────────────────────────
echo ""
echo "============================================"
echo "  Deployment complete!"
echo "============================================"
aws cloudformation describe-stacks \
  --stack-name "${STACK_NAME}-${ENVIRONMENT}" \
  --region "${REGION}" \
  --query "Stacks[0].Outputs[*].[OutputKey,OutputValue]" \
  --output table
