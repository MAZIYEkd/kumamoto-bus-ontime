terraform {
  required_version = "~> 1.17"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.75"
    }
  }

  # Bucket and region come from `terraform init -backend-config=...` (see deploy.yml).
  backend "s3" {
    key          = "kuma-bus/terraform.tfstate"
    use_lockfile = true
    encrypt      = true
  }
}

provider "aws" {
  region = var.region

  default_tags {
    tags = {
      Project = "kuma-bus"
    }
  }
}
