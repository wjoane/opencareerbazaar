# The stock MLflow image ships without the Postgres driver and the S3 client
# needed for our Postgres backend store and MinIO artifact root (verified
# against v3.14.0). This thin layer adds them; drop it if a future pinned
# image bundles psycopg2 and boto3.
FROM ghcr.io/mlflow/mlflow:v3.14.0

RUN pip install --no-cache-dir psycopg2-binary boto3
