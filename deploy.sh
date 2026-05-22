#!/usr/bin/env bash
#
# Package the Lambda code and deploy the CloudFormation stack.
# Usage: ./deploy.sh <report-bucket-name> [auto-remediate true|false]
#
set -euo pipefail

BUCKET="${1:?Usage: ./deploy.sh <report-bucket-name> [true|false]}"
AUTO_REMEDIATE="${2:-false}"
STACK_NAME="tagging-compliance"
REGION="${AWS_REGION:-us-east-1}"

echo ">> Ensuring report bucket exists: ${BUCKET}"
aws s3 mb "s3://${BUCKET}" --region "${REGION}" 2>/dev/null || true

echo ">> Packaging Lambda code"
rm -rf build && mkdir -p build
cp src/*.py build/
(cd build && zip -qr function.zip .)

echo ">> Uploading code to S3"
aws s3 cp build/function.zip "s3://${BUCKET}/lambda/function.zip"

echo ">> Deploying CloudFormation stack"
aws cloudformation deploy \
  --template-file cloudformation/template.yaml \
  --stack-name "${STACK_NAME}" \
  --capabilities CAPABILITY_IAM \
  --parameter-overrides \
      ReportBucketName="${BUCKET}" \
      AutoRemediate="${AUTO_REMEDIATE}" \
  --region "${REGION}"

echo ">> Done. Stack '${STACK_NAME}' deployed."
