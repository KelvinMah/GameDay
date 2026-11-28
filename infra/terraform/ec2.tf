# Latest Amazon Linux 2023 AMI, resolved at plan time.
data "aws_ssm_parameter" "al2023" {
  name = "/aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-x86_64"
}

resource "aws_instance" "app" {
  ami                    = data.aws_ssm_parameter.al2023.value
  instance_type          = var.instance_type
  subnet_id              = aws_subnet.public[0].id
  vpc_security_group_ids = [aws_security_group.app.id]
  iam_instance_profile   = aws_iam_instance_profile.instance.name
  monitoring             = true # 1-minute EC2 metrics
  # Needed during first boot (dnf, S3, ECR) before the EIP is attached.
  associate_public_ip_address = true

  metadata_options {
    http_tokens                 = "required" # IMDSv2 only
    http_put_response_hop_limit = 2          # containers may need IMDS for the awslogs driver
  }

  root_block_device {
    volume_size           = var.root_volume_gb
    volume_type           = "gp3"
    encrypted             = true
    delete_on_termination = true
  }

  user_data_base64 = base64gzip(templatefile("${path.module}/templates/user_data.sh.tftpl", {
    region                 = var.region
    project                = var.project
    environment            = var.environment
    artifacts_bucket       = aws_s3_bucket.artifacts.id
    ecr_repository_url     = aws_ecr_repository.app.repository_url
    app_log_group          = aws_cloudwatch_log_group.app.name
    host_log_group         = aws_cloudwatch_log_group.host.name
    container_port         = var.container_port
    metric_namespace       = local.metric_ns
    chaos_enabled          = var.chaos_enabled
    chaos_token_param      = aws_ssm_parameter.chaos_token.name
    watchdog_restart_limit = var.watchdog_restart_limit
  }))
  user_data_replace_on_change = true

  # Host scripts must be in S3 before the instance boots and pulls them.
  depends_on = [aws_s3_object.host_scripts]

  tags = { Name = "${local.name}-app" }

  lifecycle {
    # New AMI releases should not replace a running host on every plan;
    # roll the AMI deliberately with `terraform apply -replace=aws_instance.app`.
    ignore_changes = [ami]
  }
}

resource "aws_eip" "app" {
  domain   = "vpc"
  instance = aws_instance.app.id
  tags     = { Name = "${local.name}-eip" }

  depends_on = [aws_internet_gateway.main]
}
