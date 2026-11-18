# Cloud deployment of the FinNova Bank REST API

The API runs on **AWS Elastic Beanstalk** (Docker platform, Stockholm), the data is
in a **Neon PostgreSQL** database (Frankfurt), and **GitHub Actions** tests and
deploys every push to `main`.

**Public API:** http://finnova-api-0670.eu-north-1.elasticbeanstalk.com — Swagger UI at [/docs](http://finnova-api-0670.eu-north-1.elasticbeanstalk.com/docs), health check at [/health](http://finnova-api-0670.eu-north-1.elasticbeanstalk.com/health).
The `/api/v1` endpoints need the production bearer token (ask the team; it is in
the Beanstalk configuration, not in git).

```
 git push main ──► GitHub Actions ──► tests (SQLite + PostgreSQL)
                                  └─► source bundle ──► S3 ──► Elastic Beanstalk (eu-north-1)
                                                               nginx :80 ─► Docker: gunicorn :8080
                                                                                 └─► Neon PostgreSQL
```

## What is where

| Part | File | What it does |
| --- | --- | --- |
| Container | `Dockerfile`, `.dockerignore` | Python 3.12 slim, gunicorn, non-root user, only `API/` and the assistant blueprint |
| Cloud entry point | `API/wsgi.py` | checks the production config, creates the tables, trusts the nginx proxy |
| Cloud database | `API/database.py` | `DATABASE_URL` set: PostgreSQL (connection pool); not set: the local SQLite file. The same SQL runs on both |
| Health check | `GET /health` | public; status, environment, database engine and state, deployed git version. Beanstalk uses it too |
| CI/CD | `.github/workflows/api-deploy.yml` | tests on SQLite and PostgreSQL for every push and PR; on `main` also bundle, deploy and a smoke test |
| Source bundle | `scripts/eb-bundle.sh` | zip of the committed Dockerfile and API; Beanstalk builds the image from it |
| One-time cloud setup | `scripts/aws-setup.sh` | budget alert, S3 bucket, Beanstalk roles, application and environment, GitHub deploy user |

## Configuration per environment

| Setting | Development (your computer) | Production (Elastic Beanstalk) |
| --- | --- | --- |
| `FINNOVA_ENV` | `development` (default) | `production` |
| Database | SQLite file `API/finnova.db` | `DATABASE_URL` → Neon PostgreSQL |
| `FINNOVA_TOKEN` | `finnova-demo-token` | random |
| `FINNOVA_QR_SECRET`, `MOCK_GATEWAY_SECRET` | demo values | random |
| `APP_VERSION` | `local` | git commit, set by the pipeline |
| Server | `python app.py` (Flask) | `gunicorn wsgi:app` behind nginx |

The production values are Beanstalk environment properties, created by
`scripts/aws-setup.sh` and never in git. In production the API **refuses to
start** if any demo secret or the SQLite file would be used
(`check_production_config` in `API/app.py`).

GitHub Actions logs in as the IAM user `finnova-github-deploy`, which may only
deploy Elastic Beanstalk apps and upload bundles. Its access key is in the GitHub
repository secrets. (Keyless OIDC login would be better, but our AWS Free plan
project does not allow IAM OIDC providers. The project also only allows the
eu-north-1 region, which is why the API runs in Stockholm.)

## Cost

| Service | Our use | Cost |
| --- | --- | --- |
| Elastic Beanstalk | itself free | 0 |
| EC2 | one t3.micro, no load balancer | free tier / credits |
| Public IPv4 address | one | about 3.60 USD per month, from the AWS credits |
| S3 | bundles of ~100 KB, deleted after 30 days | ~0 |
| CloudWatch Logs | 7 days kept | free tier |
| Neon | a few MB of the free 0.5 GB | 0 |
| GitHub Actions | ~3 minutes per push | free |

The account is on the AWS Free plan with promotional credits, so nothing is
charged to the card; a budget alert e-mails at 0.50 and 1.00 USD. There is no load
balancer, so the URL is HTTP only (HTTPS would need a load balancer or CloudFront).

## Set it up again from zero

1. Neon: create a project at https://neon.tech (region AWS Frankfurt) and copy the connection string.
2. `aws login` (or `aws configure`), then from the repository folder:
   ```bash
   GITHUB_REPO=<owner>/<repo> BUDGET_EMAIL=<you> bash scripts/aws-setup.sh
   ```
3. Push to `main`, or run **Actions → API CI/CD → Run workflow**.

Useful commands:

```bash
# the production token
aws elasticbeanstalk describe-configuration-settings --application-name finnova-api --environment-name finnova-api-prod \
  --query "ConfigurationSettings[0].OptionSettings[?OptionName=='FINNOVA_TOKEN'].Value" --output text
# reset the cloud demo data
DATABASE_URL='postgresql://...' API/.venv/bin/python API/reset_demo.py
# stop everything (so nothing uses credits any more)
aws elasticbeanstalk terminate-environment --environment-name finnova-api-prod
```

The AI assistant needs Ollama on the same machine, so in the cloud
`/api/v1/assistant/*` answers `503 ASSISTANT_NOT_INSTALLED`; it runs locally as before.
