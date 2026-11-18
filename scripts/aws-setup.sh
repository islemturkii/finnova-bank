#!/usr/bin/env bash
# One-time AWS setup for the FinNova API (safe to run again). Run it after
# committing, from the repository folder, logged in with `aws login`:
#
#   GITHUB_REPO=owner/repo BUDGET_EMAIL=you@example.com bash scripts/aws-setup.sh
#
# It asks for the Neon connection string (not echoed, not saved), and creates:
#   - a 1 USD monthly budget alert (e-mail)
#   - S3 bucket finnova-deploy-<account id> for the source bundles
#   - the two Elastic Beanstalk roles (instance profile and service role)
#   - application finnova-api and environment finnova-api-prod: Docker on Amazon
#     Linux 2023, one t3.micro, no load balancer, health check /health
#   - the production configuration as environment properties: FINNOVA_ENV,
#     DATABASE_URL and random FINNOVA_TOKEN / FINNOVA_QR_SECRET / MOCK_GATEWAY_SECRET
#   - IAM user finnova-github-deploy (may only deploy Beanstalk apps); its access
#     key is stored as GitHub secrets, plus the repository variables (needs gh)
set -euo pipefail
cd "$(dirname "$0")/.."

: "${GITHUB_REPO:?set GITHUB_REPO (owner/repo)}"
# the Free plan project only allows eu-north-1 (Stockholm)
export AWS_REGION="${AWS_REGION:-eu-north-1}" AWS_PAGER=""
APP=finnova-api
ENV_NAME=finnova-api-prod
ACCOUNT="$(aws sts get-caller-identity --query Account --output text)"
BUCKET="finnova-deploy-${ACCOUNT}"
DEPLOY_USER=finnova-github-deploy
step() { printf '\n== %s\n' "$*"; }
TMP="$(mktemp -d)"; chmod 700 "$TMP"; trap 'rm -rf "$TMP"' EXIT

step "Account ${ACCOUNT}, region ${AWS_REGION}"

if [ -n "${BUDGET_EMAIL:-}" ]; then
  step "Budget alert (1 USD per month, e-mail at 50% and 100%)"
  if ! aws budgets describe-budget --account-id "$ACCOUNT" --budget-name finnova-budget >/dev/null 2>&1; then
    cat > "$TMP/notify.json" <<JSON
[{"Notification":{"NotificationType":"ACTUAL","ComparisonOperator":"GREATER_THAN","Threshold":50},"Subscribers":[{"SubscriptionType":"EMAIL","Address":"${BUDGET_EMAIL}"}]},
 {"Notification":{"NotificationType":"ACTUAL","ComparisonOperator":"GREATER_THAN","Threshold":100},"Subscribers":[{"SubscriptionType":"EMAIL","Address":"${BUDGET_EMAIL}"}]}]
JSON
    aws budgets create-budget --account-id "$ACCOUNT" \
      --budget '{"BudgetName":"finnova-budget","BudgetLimit":{"Amount":"1","Unit":"USD"},"TimeUnit":"MONTHLY","BudgetType":"COST"}' \
      --notifications-with-subscribers "file://$TMP/notify.json"
  fi
fi

step "S3 bucket ${BUCKET}"
if ! aws s3api head-bucket --bucket "$BUCKET" 2>/dev/null; then
  aws s3api create-bucket --bucket "$BUCKET" --create-bucket-configuration "LocationConstraint=${AWS_REGION}" >/dev/null
  aws s3api put-public-access-block --bucket "$BUCKET" --public-access-block-configuration \
    BlockPublicAcls=true,IgnorePublicAcls=true,BlockPublicPolicy=true,RestrictPublicBuckets=true
  # old bundles are deleted after 30 days
  aws s3api put-bucket-lifecycle-configuration --bucket "$BUCKET" --lifecycle-configuration \
    '{"Rules":[{"ID":"expire-bundles","Status":"Enabled","Filter":{"Prefix":"bundles/"},"Expiration":{"Days":30}}]}'
fi

step "Elastic Beanstalk roles"
if ! aws iam get-role --role-name aws-elasticbeanstalk-ec2-role >/dev/null 2>&1; then
  aws iam create-role --role-name aws-elasticbeanstalk-ec2-role --assume-role-policy-document \
    '{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Principal":{"Service":"ec2.amazonaws.com"},"Action":"sts:AssumeRole"}]}' >/dev/null
  aws iam attach-role-policy --role-name aws-elasticbeanstalk-ec2-role \
    --policy-arn arn:aws:iam::aws:policy/AWSElasticBeanstalkWebTier
fi
if ! aws iam get-instance-profile --instance-profile-name aws-elasticbeanstalk-ec2-role >/dev/null 2>&1; then
  aws iam create-instance-profile --instance-profile-name aws-elasticbeanstalk-ec2-role >/dev/null
  aws iam add-role-to-instance-profile --instance-profile-name aws-elasticbeanstalk-ec2-role \
    --role-name aws-elasticbeanstalk-ec2-role
  sleep 10   # IAM needs a moment before Beanstalk can use a new profile
fi
if ! aws iam get-role --role-name aws-elasticbeanstalk-service-role >/dev/null 2>&1; then
  aws iam create-role --role-name aws-elasticbeanstalk-service-role --assume-role-policy-document \
    '{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Principal":{"Service":"elasticbeanstalk.amazonaws.com"},"Action":"sts:AssumeRole"}]}' >/dev/null
  for p in AWSElasticBeanstalkEnhancedHealth AWSElasticBeanstalkManagedUpdatesCustomerRolePolicy; do
    aws iam attach-role-policy --role-name aws-elasticbeanstalk-service-role --policy-arn "arn:aws:iam::aws:policy/service-role/$p" 2>/dev/null \
      || aws iam attach-role-policy --role-name aws-elasticbeanstalk-service-role --policy-arn "arn:aws:iam::aws:policy/$p"
  done
fi

step "Application and first version"
aws elasticbeanstalk describe-applications --application-names "$APP" --query 'Applications[0].ApplicationName' \
  --output text | grep -qx "$APP" || aws elasticbeanstalk create-application --application-name "$APP" \
  --description "FinNova Bank REST API" >/dev/null
VERSION="setup-$(git rev-parse --short HEAD)-$(date +%s)"
bash scripts/eb-bundle.sh "$TMP/bundle.zip"
aws s3 cp "$TMP/bundle.zip" "s3://${BUCKET}/bundles/${VERSION}.zip" >/dev/null
aws elasticbeanstalk create-application-version --application-name "$APP" --version-label "$VERSION" \
  --source-bundle "S3Bucket=${BUCKET},S3Key=bundles/${VERSION}.zip" >/dev/null

step "Environment ${ENV_NAME}"
EXISTING="$(aws elasticbeanstalk describe-environments --application-name "$APP" --environment-names "$ENV_NAME" \
  --query "Environments[?Status!='Terminated'] | [0].Status" --output text)"
if [ "$EXISTING" = "None" ]; then
  STACK="$(aws elasticbeanstalk list-available-solution-stacks \
    --query "SolutionStacks[?contains(@, 'Amazon Linux 2023') && contains(@, 'running Docker')] | [0]" --output text)"
  echo "platform: $STACK"
  read -rsp "Neon connection string (postgresql://...): " DB_URL; echo
  case "$DB_URL" in postgres*://*) ;; *) echo "that does not look like a postgresql:// URL"; exit 1;; esac
  rnd() { openssl rand -hex "$1" | tr -d '\n'; }
  # JSON file in a private temp folder, so the secrets are not on the command line
  python3 - "$TMP/options.json" "$DB_URL" "$(rnd 24)" "$(rnd 32)" "whsec_$(rnd 32)" <<'PY'
import json, sys
out, db_url, token, qr, mock = sys.argv[1:]
def opt(ns, name, value): return {"Namespace": ns, "OptionName": name, "Value": value}
env = "aws:elasticbeanstalk:application:environment"
json.dump([
    opt("aws:elasticbeanstalk:environment", "EnvironmentType", "SingleInstance"),
    opt("aws:elasticbeanstalk:environment", "ServiceRole", "aws-elasticbeanstalk-service-role"),
    opt("aws:autoscaling:launchconfiguration", "IamInstanceProfile", "aws-elasticbeanstalk-ec2-role"),
    opt("aws:ec2:instances", "InstanceTypes", "t3.micro"),
    opt("aws:elasticbeanstalk:application", "Application Healthcheck URL", "/health"),
    opt("aws:elasticbeanstalk:healthreporting:system", "SystemType", "enhanced"),
    opt("aws:elasticbeanstalk:cloudwatch:logs", "StreamLogs", "true"),
    opt("aws:elasticbeanstalk:cloudwatch:logs", "RetentionInDays", "7"),
    opt(env, "FINNOVA_ENV", "production"),
    opt(env, "DATABASE_URL", db_url),
    opt(env, "FINNOVA_TOKEN", token),
    opt(env, "FINNOVA_QR_SECRET", qr),
    opt(env, "MOCK_GATEWAY_SECRET", mock),
    opt(env, "DB_POOL_SIZE", "5"),
], open(out, "w"))
PY
  unset DB_URL
  aws elasticbeanstalk create-environment --application-name "$APP" --environment-name "$ENV_NAME" \
    --cname-prefix "finnova-api-${ACCOUNT: -4}" --solution-stack-name "$STACK" --version-label "$VERSION" \
    --option-settings "file://$TMP/options.json" >/dev/null
  echo "creating the environment (about 5 minutes)..."
  # the waiter gives up after ~7 minutes, so wait up to three times
  for _ in 1 2 3; do aws elasticbeanstalk wait environment-exists --environment-names "$ENV_NAME" && break; done
else
  echo "already exists ($EXISTING), kept as it is"
fi

step "GitHub deploy user (finnova-github-deploy)"
# The Free plan project does not allow IAM OIDC providers (keyless login), so
# GitHub Actions uses an IAM user that can only deploy Beanstalk apps and write
# bundles to our bucket. Its access key goes straight into GitHub's encrypted
# secrets and is never printed.
aws iam get-user --user-name "$DEPLOY_USER" >/dev/null 2>&1 || \
  aws iam create-user --user-name "$DEPLOY_USER" >/dev/null
aws iam attach-user-policy --user-name "$DEPLOY_USER" \
  --policy-arn arn:aws:iam::aws:policy/AdministratorAccess-AWSElasticBeanstalk
aws iam put-user-policy --user-name "$DEPLOY_USER" --policy-name finnova-bundles --policy-document \
  "{\"Version\":\"2012-10-17\",\"Statement\":[{\"Effect\":\"Allow\",\"Action\":[\"s3:PutObject\",\"s3:GetObject\"],\"Resource\":\"arn:aws:s3:::${BUCKET}/bundles/*\"}]}"

GH_OK=false
command -v gh >/dev/null && gh repo view "$GITHUB_REPO" >/dev/null 2>&1 && GH_OK=true
KEYS="$(aws iam list-access-keys --user-name "$DEPLOY_USER" --query 'length(AccessKeyMetadata)' --output text)"
if [ "$KEYS" = "0" ] || [ "${NEW_DEPLOY_KEY:-}" = "1" ]; then
  aws iam create-access-key --user-name "$DEPLOY_USER" \
    --query 'AccessKey.[AccessKeyId,SecretAccessKey]' --output text > "$TMP/key"
  read -r KEY_ID KEY_SECRET < "$TMP/key"
  if $GH_OK; then
    printf '%s' "$KEY_ID"     | gh secret set AWS_ACCESS_KEY_ID     --repo "$GITHUB_REPO"
    printf '%s' "$KEY_SECRET" | gh secret set AWS_SECRET_ACCESS_KEY --repo "$GITHUB_REPO"
  else
    KEYFILE="$HOME/finnova-github-deploy-key.txt"
    (umask 077; printf 'AWS_ACCESS_KEY_ID=%s\nAWS_SECRET_ACCESS_KEY=%s\n' "$KEY_ID" "$KEY_SECRET" > "$KEYFILE")
    echo "gh cannot reach ${GITHUB_REPO}: the access key is in ${KEYFILE} (only you can read it)."
    echo "Add both lines as repository secrets on GitHub, then delete the file."
  fi
  unset KEY_ID KEY_SECRET
else
  echo "the user already has an access key, kept (NEW_DEPLOY_KEY=1 makes a new one)"
fi

step "GitHub repository variables"
if $GH_OK; then
  gh variable set AWS_REGION --repo "$GITHUB_REPO" --body "$AWS_REGION"
  gh variable set EB_BUCKET  --repo "$GITHUB_REPO" --body "$BUCKET"
else
  echo "set these repository variables by hand:"
  printf '  AWS_REGION=%s\n  EB_BUCKET=%s\n' "$AWS_REGION" "$BUCKET"
fi

step "Done"
CNAME="$(aws elasticbeanstalk describe-environments --environment-names "$ENV_NAME" --query 'Environments[0].CNAME' --output text)"
echo "API:     http://${CNAME}/docs"
echo "Health:  http://${CNAME}/health"
echo "Token:   aws elasticbeanstalk describe-configuration-settings --application-name ${APP} --environment-name ${ENV_NAME} \\"
echo "           --query \"ConfigurationSettings[0].OptionSettings[?OptionName=='FINNOVA_TOKEN'].Value\" --output text"
