#!/usr/bin/env bash
# Run once in AWS CloudShell. Everything goes to Tokyo, whatever region the console shows.
# Running it again updates the stack.
set -euo pipefail
cd "$(dirname "$0")"

STACK=kuma-bus-bootstrap
REGION=ap-northeast-1
account=$(aws sts get-caller-identity --query Account --output text)
echo "Account $account, region $REGION"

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

cat <<TEXT

Done. Add this variable. It is not a secret.

  AWS_ACCOUNT_ID   $account
  https://github.com/MAZIYEkd/kumamoto-bus-ontime/settings/variables/actions/new

Add this secret to get a mail when costs pass the budget or the data stops.

  ALERT_EMAIL      your address
  https://github.com/MAZIYEkd/kumamoto-bus-ontime/settings/secrets/actions/new

Then run the "deploy" workflow.
TEXT
