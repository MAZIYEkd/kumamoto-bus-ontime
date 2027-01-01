#!/usr/bin/env bash
# Run once in AWS CloudShell, in the region the project should live in (ap-northeast-1).
# Running it again updates the stack.
set -euo pipefail
cd "$(dirname "$0")"

STACK=kuma-bus-bootstrap
REGION="${AWS_REGION:-ap-northeast-1}"
echo "Account $(aws sts get-caller-identity --query Account --output text), region $REGION"

# An account can have one provider for GitHub. Reuse it, unless this stack made it itself.
provider=$(aws iam list-open-id-connect-providers \
  --query "OpenIDConnectProviderList[?ends_with(Arn, '/token.actions.githubusercontent.com')].Arn" \
  --output text)
ours=$(aws cloudformation describe-stack-resources --region "$REGION" --stack-name "$STACK" \
  --query "StackResources[?LogicalResourceId=='OidcProvider'].PhysicalResourceId" \
  --output text 2>/dev/null || true)
if [[ -n "$provider" && "$provider" == "$ours" ]]; then
  provider=""
fi

aws cloudformation deploy --region "$REGION" --stack-name "$STACK" \
  --template-file bootstrap.yaml --capabilities CAPABILITY_NAMED_IAM \
  --no-fail-on-empty-changeset \
  --parameter-overrides "ExistingOidcProviderArn=$provider"

output() {
  aws cloudformation describe-stacks --region "$REGION" --stack-name "$STACK" \
    --query "Stacks[0].Outputs[?OutputKey=='$1'].OutputValue" --output text
}
cat <<TEXT

Done. In the GitHub repository, under Settings > Secrets and variables > Actions, add

  Variables
    AWS_ROLE_ARN     $(output DeployRoleArn)
    AWS_REGION       $REGION
    TF_STATE_BUCKET  $(output StateBucketName)
  Secrets
    ALERT_EMAIL      the address for alarms and budget alerts

The three variables are not secret. Then run the "deploy" workflow.
TEXT
