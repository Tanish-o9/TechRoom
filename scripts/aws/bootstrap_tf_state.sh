#!/usr/bin/env bash
set -euo pipefail

# Bootstrap dedicated S3 bucket for Terraform remote state (ap-south-1).
# Separate from application backups; versioning enabled, NO destructive lifecycle rules.

AWS_REGION="${AWS_REGION:-ap-south-1}"
ACCOUNT_ID="$(aws sts get-caller-identity --query Account --output text)"
STATE_BUCKET="${STATE_BUCKET:-techroom-tfstate-${ACCOUNT_ID}-${AWS_REGION}}"

echo "Bootstrapping Terraform state bucket: s3://${STATE_BUCKET} (${AWS_REGION})"
if ! aws s3api head-bucket --bucket "${STATE_BUCKET}" 2>/dev/null; then
  aws s3api create-bucket \
    --bucket "${STATE_BUCKET}" \
    --region "${AWS_REGION}" \
    --create-bucket-configuration "LocationConstraint=${AWS_REGION}"
fi

aws s3api put-public-access-block \
  --bucket "${STATE_BUCKET}" \
  --public-access-block-configuration \
    "BlockPublicAcls=true,IgnorePublicAcls=true,BlockPublicPolicy=true,RestrictPublicBuckets=true"

aws s3api put-bucket-versioning \
  --bucket "${STATE_BUCKET}" \
  --versioning-configuration "Status=Enabled"

aws s3api put-bucket-encryption \
  --bucket "${STATE_BUCKET}" \
  --server-side-encryption-configuration \
    '{"Rules":[{"ApplyServerSideEncryptionByDefault":{"SSEAlgorithm":"AES256"},"BucketKeyEnabled":true}]}'

POLICY=$(cat <<EOF
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Sid": "DenyInsecureTransport",
      "Effect": "Deny",
      "Principal": "*",
      "Action": "s3:*",
      "Resource": [
        "arn:aws:s3:::${STATE_BUCKET}",
        "arn:aws:s3:::${STATE_BUCKET}/*"
      ],
      "Condition": {
        "Bool": {
          "aws:SecureTransport": "false"
        }
      }
    }
  ]
}
EOF
)

aws s3api put-bucket-policy --bucket "${STATE_BUCKET}" --policy "${POLICY}"
echo "State bucket ready. Create infrastructure/aws/backend.hcl with:"
echo "bucket = \"${STATE_BUCKET}\""
