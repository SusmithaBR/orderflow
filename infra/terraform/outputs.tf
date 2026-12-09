output "url" { value = "http://${aws_lb.app.dns_name}" }
output "ecr_repository" { value = aws_ecr_repository.app.repository_url }
