resource "aws_ecr_repository" "app" {
  name = var.project
  # Immutable tags: a git-SHA tag always points at the same image, so a
  # rollback to "the previous SHA" is guaranteed to run the exact bits that
  # were running before.
  image_tag_mutability = "IMMUTABLE"
  force_delete         = false

  image_scanning_configuration {
    scan_on_push = true
  }

  encryption_configuration {
    encryption_type = "AES256"
  }
}

resource "aws_ecr_lifecycle_policy" "app" {
  repository = aws_ecr_repository.app.name
  policy = jsonencode({
    rules = [
      {
        rulePriority = 1
        description  = "Drop untagged layers after 3 days"
        selection = {
          tagStatus   = "untagged"
          countType   = "sinceImagePushed"
          countUnit   = "days"
          countNumber = 3
        }
        action = { type = "expire" }
      },
      {
        rulePriority = 2
        description  = "Keep the last ${var.ecr_keep_images} tagged images (rollback window)"
        selection = {
          tagStatus      = "tagged"
          tagPatternList = ["*"]
          countType      = "imageCountMoreThan"
          countNumber    = var.ecr_keep_images
        }
        action = { type = "expire" }
      },
    ]
  })
}

# ----------------------------------------------------- host script bundle
# The deploy/rollback/watchdog scripts are versioned in git, uploaded here by
# Terraform, pulled by the instance at boot, and re-synced by every deploy so
# script fixes ship without replacing the instance.
resource "aws_s3_bucket" "artifacts" {
  bucket_prefix = "${local.name}-artifacts-"
  force_destroy = true
}

resource "aws_s3_bucket_versioning" "artifacts" {
  bucket = aws_s3_bucket.artifacts.id
  versioning_configuration {
    status = "Enabled"
  }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "artifacts" {
  bucket = aws_s3_bucket.artifacts.id
  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

resource "aws_s3_bucket_public_access_block" "artifacts" {
  bucket                  = aws_s3_bucket.artifacts.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

locals {
  host_script_dir = "${path.module}/../../deploy/host"
  host_files      = fileset(local.host_script_dir, "**")
}

resource "aws_s3_object" "host_scripts" {
  for_each = local.host_files
  bucket   = aws_s3_bucket.artifacts.id
  key      = "host/${each.value}"
  source   = "${local.host_script_dir}/${each.value}"
  etag     = filemd5("${local.host_script_dir}/${each.value}")
}

# ------------------------------------------------------------ chaos token
resource "random_password" "chaos_token" {
  length  = 32
  special = false
}

resource "aws_ssm_parameter" "chaos_token" {
  name        = "/${var.project}/${var.environment}/chaos-token"
  description = "Shared secret for the /chaos endpoints"
  type        = "SecureString"
  value       = random_password.chaos_token.result
}
