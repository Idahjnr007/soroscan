# Kubernetes manifests

These manifests deploy the Next.js dashboard, SoroScan API, Celery workers and beat scheduler,
service routing, backups, and optional monitoring resources. The API and worker
deployments expect external PostgreSQL and Redis services; this directory does
not provision either database.

## Prerequisites

- A Kubernetes cluster with `kubectl` access.
- Reachable PostgreSQL and Redis instances, and an image registry containing
  `soroscan/frontend:v1.0.0`, `soroscan/backend:v1.0.0` and `soroscan/pg-backup:latest` (adjust image names
  and tags for your deployment).
- A `soroscan` namespace and the `soroscan-config` ConfigMap.
- A `soroscan-secrets` Secret with the Django, database, Redis, and indexer
  values required by the application. Create it directly, or install the
  External Secrets Operator and configure the `SecretStore` referenced by
  `secret-reference.yaml` before applying that resource.
- For `servicemonitor.yaml` and `prometheus-rules.yaml`, install the Prometheus
  Operator and its `ServiceMonitor` and `PrometheusRule` CRDs. Configure its
  selectors to include the manifests' `prometheus: kube-prometheus` label.
- For `ingress.yaml`, install an ingress controller and create any referenced
  TLS Secret. Backup jobs additionally require appropriate object-storage
  credentials and a configured bucket.

## Apply order

Run commands from the repository root. Change the namespace, image references,
storage settings, and hostnames to match your environment before applying.

1. Install prerequisite operators and CRDs, configure external PostgreSQL and
   Redis, and prepare the image registry and credentials.
1. Create the namespace:

   ```bash
   kubectl apply -f k8s/namespace.yaml
   ```

1. Create the application configuration and credentials. Apply
   `configmap.yaml`; create the `soroscan-secrets` Secret directly or apply
   `secret-reference.yaml` after configuring its `SecretStore`. If using
   backups, also apply `backup-configmap.yaml` and provide the required storage
   credentials.
1. Apply the application workloads and their services:

   ```bash
   kubectl apply -f k8s/serviceaccount.yaml
   kubectl apply -f k8s/backend-deployment.yaml
   kubectl apply -f k8s/worker-deployment.yaml
   kubectl apply -f k8s/beat-cronjob.yaml
   kubectl apply -f k8s/service.yaml
   kubectl apply -f k8s/frontend-deployment.yaml
   kubectl apply -f k8s/frontend-service.yaml
   kubectl apply -f k8s/worker-metrics-service.yaml
   kubectl apply -f k8s/hpa.yaml
   ```

   `hpa.yaml` requires [metrics-server](https://github.com/kubernetes-sigs/metrics-server).
   The backend and worker deployments do not set `spec.replicas`; their
   HorizontalPodAutoscalers own the replica count. All scale on average CPU
   utilization relative to each container's CPU request:

   | Deployment | Min | Max | CPU target |
   | --- | --- | --- | --- |
   | `soroscan-backend` | 2 | 10 | 70% |
   | `soroscan-worker-high` | 1 | 8 | 75% |
   | `soroscan-worker-default` | 1 | 6 | 75% |
   | `soroscan-worker-low` | 1 | 4 | 75% |
   | `soroscan-worker-backfill` | 1 | 3 | 75% |

1. Apply `ingress.yaml` after configuring its hostname, ingress class, and TLS
   Secret.
1. Apply `backup-cronjob.yaml` only after configuring the backup image, bucket,
   credentials, and `backup-configmap.yaml`.
1. Apply `servicemonitor.yaml` and `prometheus-rules.yaml` after the Prometheus
   Operator CRDs and selector labels are in place.
1. Import `grafana-dashboard.json` into Grafana separately. Files in
   `grafana-templates/` are dashboard templates, not Kubernetes resources.

## Manifest inventory

| File | Purpose |
| --- | --- |
| `namespace.yaml` | Creates the `soroscan` namespace. |
| `configmap.yaml` | Public API origin and non-secret Django, RPC and Celery configuration. |
| `secret-reference.yaml` | Optional External Secrets Operator resource that creates `soroscan-secrets`. |
| `serviceaccount.yaml` | Dedicated `soroscan` ServiceAccount used by the frontend, backend, worker and beat pods, with API token automounting disabled. |
| `backend-deployment.yaml` | Django API deployment, including migrations, static collection, and HTTP probes. |
| `service.yaml` | ClusterIP service routing API traffic to backend pods. |
| `worker-deployment.yaml` | High-, default-, low-priority, and backfill Celery worker deployments; exposes prefork-safe Prometheus metrics on port 9100. |
| `worker-metrics-service.yaml` | ClusterIP service routing Prometheus scrapes to worker pods. |
| `hpa.yaml` | CPU-based HorizontalPodAutoscalers for the backend and each worker deployment. |
| `beat-cronjob.yaml` | Single-replica Celery beat scheduler deployment. |
| `frontend-deployment.yaml` | Standalone Next.js on port 3000 with HTTP probes on the public asset `/file.svg`. |
| `frontend-service.yaml` | ClusterIP port 80 targeting the dashboard HTTP port. |
| `ingress.yaml` | Routes backend prefixes to Django and remaining paths to Next.js. |
| `networkpolicy.yaml` | Namespace traffic rules including ingress-nginx access to dashboard pods. |
| `backup-configmap.yaml` | Object-storage bucket, prefixes, and retention settings for backups. |
| `backup-cronjob.yaml` | Scheduled PostgreSQL backup job. |
| `servicemonitor.yaml` | Prometheus Operator scrape configuration for backend and worker metrics. |
| `prometheus-rules.yaml` | Prometheus Operator alert rules, including Celery queue and task-failure alerts. |
| `grafana-dashboard.json` | Grafana dashboard definition to import separately. |
| `grafana-templates/` | Grafana dashboard templates; not applied with `kubectl`. |

## Dashboard image and local verification

The raw manifests use one origin. Set the host in `ingress.yaml` and set
`NEXT_PUBLIC_API_URL` in `configmap.yaml` to its browser-visible origin without
a trailing slash. Use HTTPS with TLS in production. If Django uses a custom
`ADMIN_URL_PATH`, change the matching ingress prefix. The longer Django routes
include `/api`, `/v1`, `/graphql`, `/admin`, `/static`, `/ws`, `/metrics`,
`/health` and `/ready`. Other paths, including `/_next`, use the dashboard.

The following is a Minikube procedure for a disposable cluster with the ingress
addon and an ingress controller in the `ingress-nginx` namespace. Adjust the
namespace selector if needed. Run from the repository root using a POSIX shell
after applying the namespace and service account. The backend checks also
require the configured database, Redis, secrets and backend image described above.

```sh
kubectl apply -f k8s/configmap.yaml
origin=$(kubectl -n soroscan get configmap soroscan-config -o jsonpath='{.data.NEXT_PUBLIC_API_URL}')
docker build -f soroscan-frontend/Dockerfile.frontend \
  --build-arg NEXT_PUBLIC_API_URL="$origin" \
  --build-arg NEXT_PUBLIC_GRAPHQL_URL="$origin/graphql/" \
  -t soroscan/frontend:v1.0.0 .
minikube image load soroscan/frontend:v1.0.0
kubectl apply -f k8s/frontend-deployment.yaml -f k8s/frontend-service.yaml
kubectl apply -f k8s/networkpolicy.yaml -f k8s/ingress.yaml
kubectl -n soroscan rollout status deployment/soroscan-frontend
kubectl -n soroscan get pods
curl -i -H 'Host: soroscan.example.com' "http://$(minikube ip)/"
curl -i -H 'Host: soroscan.example.com' "http://$(minikube ip)/file.svg"
curl -i -H 'Host: soroscan.example.com' "http://$(minikube ip)/health/"
```

Expect the dashboard or its locale redirect, the SVG asset and Django health
respectively. For browser access, map the example hostname to the reachable
ingress address. Next.js inlines public variables at build time. Changing the
ConfigMap alone cannot update browser bundles. Rebuild and roll out a new image
tag when the origin changes. The frontend receives only the public API setting
from the ConfigMap and does not need the Django Secret.

## Read-only workload verification

The raw application pods and corresponding Helm defaults use RuntimeDefault
seccomp, read-only container roots and dropped capabilities. Per-pod emptyDir
volumes provide temporary storage, Django logs, shared collected static files
and the Next.js cache. Worker metrics use `/tmp/prometheus-multiproc`. Beat
keeps its PID and schedule under `/tmp`. The backup job stages its dump there.
These files disappear when pods are replaced. Forward logs externally for retention.

```sh
kubeconform -strict -summary -ignore-missing-schemas k8s/*.yaml
helm lint ./helm-chart
helm template soroscan ./helm-chart --set backup.enabled=true
kubectl -n soroscan get pods -o wide
kubectl -n soroscan describe pods
kubectl -n soroscan logs deployment/soroscan-backend -c collectstatic
kubectl -n soroscan logs deployment/soroscan-beat
```

Check that init containers complete, serving pods become Ready, workers and
beat stay running, and no read-only filesystem errors appear in logs or events.
Check backup job logs only with a configured disposable backup destination.
