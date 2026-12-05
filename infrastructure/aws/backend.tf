terraform {
  # Dedicated remote S3 state backend with native S3 lockfile (Terraform >= 1.10).
  # Initialize after running scripts/aws/bootstrap_tf_state.sh:
  #   terraform init -backend-config=backend.hcl
  backend "s3" {
    key          = "staging/terraform.tfstate"
    region       = "ap-south-1"
    encrypt      = true
    use_lockfile = true
  }
}
