# The stock MLflow image ships without the Postgres driver and the S3 client
# needed for our Postgres backend store and MinIO artifact root (verified
# against v3.19.0). This thin layer adds them; drop it if a future pinned
# image bundles psycopg and boto3.
# The same version as the client in constraints.txt.
FROM ghcr.io/mlflow/mlflow:v3.19.0

RUN pip install --no-cache-dir "psycopg[binary]==3.3.11" boto3==1.45.11
