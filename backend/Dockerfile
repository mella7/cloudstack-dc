FROM python:3.12-slim

# Terraform is the engine: without it the image only works in dry run.
# TARGETARCH is set by buildx (amd64 or arm64), so the same file builds both.
ARG TERRAFORM_VERSION=1.9.8
ARG TARGETARCH=amd64
RUN apt-get update && apt-get install -y --no-install-recommends curl unzip ca-certificates \
    && curl -fsSLo /tmp/tf.zip "https://releases.hashicorp.com/terraform/${TERRAFORM_VERSION}/terraform_${TERRAFORM_VERSION}_linux_${TARGETARCH}.zip" \
    && unzip -d /usr/local/bin /tmp/tf.zip && rm /tmp/tf.zip \
    && apt-get purge -y unzip && rm -rf /var/lib/apt/lists/*

RUN useradd --create-home --uid 10001 portal
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
RUN mkdir -p /data && chown -R portal /data /app
USER portal

ENV DATABASE_URL=sqlite:////data/portal.db WORKSPACE_ROOT=/data/workspaces
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
