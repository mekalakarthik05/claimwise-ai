# Model serving status

The backend has a private HTTP client abstraction for a configurable ClaimWise-SLM endpoint and validates returned document-analysis data with Pydantic. The test fixture is permitted only with both `APP_ENV=test` and `CLAIMWISE_MODEL_TEST_MODE=true`. It is not production inference.

There is no model server implementation or Docker image in this repository, and no trained checkpoint is available. Model health/inference has not been tested against a real endpoint. Keep `CLAIMWISE_MODEL_ENABLED=false` until an independently evaluated model is deployed.

The future serving service should be private to the backend network, authenticate requests, enforce request/response size limits and timeouts, validate structured output, avoid logging document contents, and expose a health endpoint. Select CPU/GPU serving only after measuring the actual checkpoint and hardware. Do not expose a model-service credential to the React app.
