# Deploy the overnight crawler to AWS

The production collector runs as one scheduled ECS Fargate task. EventBridge Scheduler starts it
daily at 03:00 Africa/Nairobi, RDS stores observations, S3 stores the reviewed seed and compressed
raw responses, and CloudWatch/SNS report failures. The Terraform schedule defaults to `DISABLED` so
an infrastructure apply cannot start crawling before a manual smoke test succeeds.

## Before applying

You need:

- an AWS account and CLI credentials with permission to create the resources in `infra/terraform`;
- Docker and Terraform 1.8 or newer;
- the real monitored crawler contact already used locally;
- an alert email address; and
- the reviewed URL file at `.local/reviewed_urls.txt`.

Applying the stack creates billable resources, including RDS. `use_fixed_egress=true` additionally
creates a continuously billed NAT Gateway and Elastic IP. Keep the schedule and fixed egress off for
the first apply, inspect the plan, and enable them deliberately.

## 1. Configure and create the infrastructure

```bash
cp infra/terraform/terraform.tfvars.example infra/terraform/terraform.tfvars
```

Replace the contact, alert email and `image_tag` with real values. Use the current Git commit SHA as
the immutable image tag, but keep `schedule_enabled = false`.

```bash
terraform -chdir=infra/terraform init
terraform -chdir=infra/terraform plan -out=crawler.tfplan
terraform -chdir=infra/terraform apply crawler.tfplan
```

Terraform state is excluded from Git. Store it securely and move it to an encrypted remote backend
before more than one operator manages this stack. The database password is generated and managed by
RDS; Terraform never receives the password value.

## 2. Build and push the exact crawler revision

```bash
AWS_REGION=af-south-1
IMAGE_TAG=$(git rev-parse --short=12 HEAD)
ECR_URL=$(terraform -chdir=infra/terraform output -raw ecr_repository_url)
aws ecr get-login-password --region "$AWS_REGION" | \
  docker login --username AWS --password-stdin "${ECR_URL%%/*}"
docker build --platform linux/amd64 --tag "$ECR_URL:$IMAGE_TAG" .
docker push "$ECR_URL:$IMAGE_TAG"
```

Ensure `image_tag` in `terraform.tfvars` is exactly `$IMAGE_TAG`, then apply again if it changed.
The ECR repository rejects overwriting an existing tag.

## 3. Upload the reviewed seed

Validation happens again inside the task. An empty, duplicate, oversized, non-UTF-8 or disallowed
URL file stops the task before any page is requested.

```bash
SEED_URI=$(terraform -chdir=infra/terraform output -raw seed_uri)
aws s3 cp .local/reviewed_urls.txt "$SEED_URI" --sse AES256
```

The bucket is private and versioned. Updating the seed does not require a new image deployment.

## 4. Run one task manually

```bash
CLUSTER=$(terraform -chdir=infra/terraform output -raw ecs_cluster_name)
TASK_DEFINITION=$(terraform -chdir=infra/terraform output -raw task_definition_arn)
NETWORK=$(terraform -chdir=infra/terraform output -raw aws_cli_network_configuration)
TASK_ARN=$(aws ecs run-task \
  --cluster "$CLUSTER" \
  --task-definition "$TASK_DEFINITION" \
  --launch-type FARGATE \
  --network-configuration "$NETWORK" \
  --query 'tasks[0].taskArn' \
  --output text)
aws ecs wait tasks-stopped --cluster "$CLUSTER" --tasks "$TASK_ARN"
aws ecs describe-tasks \
  --cluster "$CLUSTER" \
  --tasks "$TASK_ARN" \
  --query 'tasks[0].containers[0].{exitCode:exitCode,reason:reason}'
```

Do not enable the schedule unless the container exit code is `0`, the CloudWatch log ends with a
healthy JSON result, and the database and S3 bucket contain the new run.

## 5. Enable the daily schedule

Confirm the SNS email subscription sent by AWS. Then set `schedule_enabled = true`, inspect the plan
and apply it:

```bash
terraform -chdir=infra/terraform plan -out=enable-schedule.tfplan
terraform -chdir=infra/terraform apply enable-schedule.tfplan
aws scheduler get-schedule \
  --name "$(terraform -chdir=infra/terraform output -raw schedule_name)" \
  --query '{state:State,expression:ScheduleExpression,timezone:ScheduleExpressionTimezone}'
```

The expected result is an enabled daily schedule in `Africa/Nairobi`. EventBridge retries launch
failures twice and then writes the invocation to the SQS dead-letter queue. Non-zero task exits,
unhealthy crawl markers and dead-letter messages all notify the SNS topic.

## Fixed egress

The default task receives a changing public IP but always identifies itself with the configured
user agent and contact. Set `use_fixed_egress = true` only when a stable allow-listable IP is needed.
Terraform then moves tasks into private subnets behind one NAT Gateway and outputs
`fixed_egress_ip`. Re-run the manual smoke test after changing network mode.
