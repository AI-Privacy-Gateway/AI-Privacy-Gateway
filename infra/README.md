# Observability stack (F8 scaffold)

Local Collector + Prometheus + Grafana for the optional OpenTelemetry path. Nothing here is
required to run the gateway, and nothing is exported while `DLP_OTEL_ENABLED` is off (the
default).

```bash
docker compose -f infra/docker-compose.yml up -d
```

- Collector: OTLP on `localhost:4317` (gRPC) / `localhost:4318` (HTTP), Prometheus exporter on
  `localhost:8889`.
- Prometheus: <http://localhost:9090>.
- Grafana: <http://localhost:3000>. Set `GRAFANA_ADMIN_PASSWORD` before exposing it; the compose
  default is a placeholder.

The local backend's `/metrics` route is mounted only when `DLP_OTEL_ENABLED` is on, and requires
a loopback peer plus the install token (`Authorization: Bearer <token>`). A Prometheus running
on the same host can scrape it with that header; a remote scraper cannot reach it by design.

Provisioning directories are intentionally empty so a deployment can drop in datasources and
dashboards without changing the compose file:

- `provisioning/grafana/datasources/`
- `provisioning/grafana/dashboards/`
- `provisioning/prometheus/`

Telemetry is metadata only. Do not add prompt text, file content, entity values, vault values,
surrogate values or conversation IDs to a metric, span, log or dashboard variable. See
`docs/observability.md`.
