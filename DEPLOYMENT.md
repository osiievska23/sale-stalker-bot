## Deployment instructions

1. Create and fill deployment config:
```
cp infra/backend.poc.hcl.example infra/backend.poc.hcl
cp infra/environments/poc/poc.tfvars.example infra/environments/poc/poc.tfvars
cp infra/environments/poc/poc.env.example infra/environments/poc/poc.env
```
Ensure the referenced SSM parameters and Terraform state bucket exist.
2. Validate and review the plan:
```
task setup
task check
task deploy
terraform -chdir=infra/environments/poc show tfplan
```
3. Apply and inspect outputs:
```
task deploy:apply
terraform -chdir=infra/environments/poc output
```
4. Check logs
```
aws logs tail /aws/lambda/sale-stalker-poc-bot --since 10m
aws logs tail /aws/lambda/sale-stalker-poc-retry-consumer --since 10m
```