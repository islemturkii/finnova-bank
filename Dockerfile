# FinNova Bank REST API, the image that runs on AWS Elastic Beanstalk (Docker platform).
# Built from the repository folder:  docker build -t finnova-api .
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=8080

WORKDIR /srv

COPY API/requirements.txt API/requirements.txt
RUN pip install --no-cache-dir -r API/requirements.txt

# the API imports the assistant blueprint from ../Assistant. Its LangChain and
# Ollama parts are not installed here, so /api/v1/assistant answers 503.
COPY API/ API/
COPY Assistant/finnova_assistant/ Assistant/finnova_assistant/

# do not run as root
RUN useradd --create-home --uid 10001 finnova && chown -R finnova /srv
USER finnova

WORKDIR /srv/API
EXPOSE 8080
# 1 worker with 8 threads: the t3.micro has 2 small vCPUs, and the requests mostly
# wait for the database
CMD exec gunicorn --bind ":${PORT}" --workers 1 --threads 8 --timeout 60 --access-logfile - wsgi:app
