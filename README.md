# OrderFlow — Order Management API with CI/CD, Tests and AWS Deployment

A production-style backend for a small retailer: products, orders with stock reservation, an order
status workflow, JWT authentication with roles, and Prometheus metrics. The project is built to show
the whole software delivery path — code, automated tests, security scans, container, CI/CD pipeline
and infrastructure as code.

**Stack:** Python, FastAPI, SQLAlchemy, PostgreSQL / SQLite, JWT, pytest, Docker, Docker Compose,
GitHub Actions, Terraform, AWS (ECR, ECS Fargate, ALB, CloudWatch, Secrets Manager), Prometheus.

## Run it

```bash
pip install -r requirements-dev.txt
uvicorn app.main:app --reload          # http://127.0.0.1:8000/docs  (interactive Swagger UI)
pytest -q --cov=app                    # 30 tests, 100% line coverage
ruff check app tests && bandit -r app && pip-audit -r requirements.txt

docker compose up --build              # API + PostgreSQL + Prometheus (http://localhost:9090)
```

Demo logins: `admin / admin-dev-pass` (can manage products and order status) and
`clerk / clerk-dev-pass` (can place and view orders). Set `ADMIN_PASSWORD`, `CLERK_PASSWORD` and
`JWT_SECRET` in the environment for anything real.

## API

| Method | Path | Role | Purpose |
|---|---|---|---|
| POST | `/auth/token` | — | Log in, get a JWT |
| POST | `/products` | admin | Create product |
| GET | `/products?limit&offset` | — | List products (paginated) |
| POST | `/orders` | any user | Place an order; reserves stock atomically |
| GET | `/orders/{id}` | any user | Order details |
| PATCH | `/orders/{id}/status` | admin | CREATED → PAID → SHIPPED → DELIVERED, or CANCELLED (releases stock) |
| GET | `/health`, `/metrics` | — | Health check, Prometheus metrics |

Pricing rule: subtotal, minus 5% when above Rs 10,000, plus 18% GST, rounded half-up to paise.

## What each part demonstrates

| Area | Where | Detail |
|---|---|---|
| Backend design | `app/` | Business rules isolated in `domain.py` (pure functions), DB in `db.py`, HTTP in `main.py` |
| Data integrity | `create_order` | Conditional `UPDATE ... WHERE stock >= qty` prevents overselling under concurrency; whole order rolls back if any line fails |
| Security | `security.py`, `main.py` | Salted PBKDF2 password hashes, constant-time compare, JWT expiry, role checks, input validation with Pydantic, no secrets in code |
| Testing / QA | `tests/`, `docs/TEST_PLAN.md` | Unit, API, negative, authorization and concurrency tests; boundary-value and state-transition design; traceability matrix; sample bug report |
| CI/CD | `.github/workflows/ci.yml` | Lint → tests with 90% coverage gate → bandit → pip-audit → Docker build → Trivy image scan → container smoke test → push to ECR and redeploy ECS on `main` |
| Containers | `Dockerfile`, `docker-compose.yml` | Multi-stage build, non-root user, health check; local stack with PostgreSQL and Prometheus |
| Infrastructure as code | `infra/terraform/` | ECR, ECS Fargate service (2 tasks), ALB with health checks, least-access security groups, CloudWatch logs, JWT secret from Secrets Manager |
| Monitoring | `monitoring/` | Request count / latency / order metrics; alert rules for error rate > 5% and p95 latency > 500 ms |

## Deploying to AWS

```bash
cd infra/terraform
terraform init
terraform apply -var 'database_url=postgresql+psycopg://USER:PASS@HOST:5432/orderflow' \
                -var 'jwt_secret_arn=arn:aws:secretsmanager:...'
```
Then set the repository variable `AWS_REGION` and secret `AWS_DEPLOY_ROLE_ARN` in GitHub, and every
push to `main` builds, scans and deploys the new image. **AWS resources cost money — run
`terraform destroy` when you are done.**
