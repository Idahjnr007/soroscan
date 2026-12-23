# SoroScan Helm Chart

Deploys the SoroScan Django backend, Celery workers and beat scheduler, Service,
optional Ingress, autoscaling, PodDisruptionBudget, ServiceMonitor, NetworkPolicy,
and the PostgreSQL backup CronJob.

## Prerequisites

- Helm 3.8 or newer.
- Kubernetes 1.24 or newer.
- `kubectl` configured for the target cluster.
- A local cluster for testing, such as [kind](https://kind.sigs.k8s.io/) or
  minikube.
- A container registry reachable by the cluster for the backend and backup
  images.
- A PostgreSQL database and Redis instance reachable from the cluster.

The commands in this README are written for a local kind cluster. Create one
with `kind create cluster --name soroscan`; the same Helm commands work with
minikube after `minikube start`.

## Install

Run the chart with the minimum required overrides. Replace the image repository,
tag, and secret values before installing:

```bash
helm upgrade --install soroscan ./helm-chart \
  --namespace soroscan \
  --create-namespace \
  --set image.repository=your-registry/soroscan-backend \
  --set image.tag=v1.0.0 \
  --set secrets.data.SECRET_KEY=change-me \
  --set secrets.data.DATABASE_URL='postgresql://user:pass@postgres:5432/soroscan' \
  --set secrets.data.REDIS_URL='redis://redis:6379/0'
```

To use an externally managed Secret instead of letting the chart create one:

```bash
kubectl create namespace soroscan
kubectl create secret generic soroscan-secrets \
  --namespace soroscan \
  --from-literal=SECRET_KEY=change-me \
  --from-literal=DATABASE_URL='postgresql://user:pass@postgres:5432/soroscan' \
  --from-literal=REDIS_URL='redis://redis:6379/0' \
  --from-literal=SOROSCAN_CONTRACT_ID='' \
  --from-literal=INDEXER_SECRET_KEY=''

helm upgrade --install soroscan ./helm-chart \
  --namespace soroscan \
  --set secrets.create=false \
  --set secrets.existingSecret=soroscan-secrets
```

### Secrets and ConfigMaps

- The chart always renders a ConfigMap named `<release>-config` (for release
  `soroscan`, `soroscan-config`) from `config` and `env`. Every value is quoted
  as a string.
- When `secrets.create=true` (the default), the chart renders a Secret named
  `<release>-secrets` from `secrets.data`. The `SECRET_KEY`, `DATABASE_URL`, and
  `REDIS_URL` keys must be non-empty.
- When `secrets.create=false`, the chart does not create a Secret and all pods
  use the Secret named by `secrets.existingSecret`, which must be non-empty and
  contain the same keys.
- When `backup.enabled=true`, the chart also renders the
  `<release>-backup-config` ConfigMap from `backup.config`.

### Values validation

`values.schema.json` validates values during `helm lint`, `helm template`, and
`helm install`/`helm upgrade`. Wrong types, missing required keys, invalid
enums, and unknown keys in structured objects fail before resources are applied.
For example, `--set replicaCount=two` fails with an error stating that
`replicaCount` must be an integer.

## Enable ingress

```bash
helm upgrade --install soroscan ./helm-chart \
  --namespace soroscan \
  --set ingress.enabled=true \
  --set ingress.className=nginx \
  --set 'ingress.hosts[0].host=soroscan.example.com' \
  --set 'ingress.hosts[0].paths[0].path=/' \
  --set 'ingress.hosts[0].paths[0].pathType=Prefix'
```

Add TLS entries in a values file:

```yaml
ingress:
  enabled: true
  tls:
    - secretName: soroscan-tls
      hosts:
        - soroscan.example.com
```

## Enable autoscaling, disruption budget, and monitoring

```bash
helm upgrade --install soroscan ./helm-chart \
  --namespace soroscan \
  --set autoscaling.enabled=true \
  --set autoscaling.minReplicas=2 \
  --set autoscaling.maxReplicas=10 \
  --set podDisruptionBudget.enabled=true \
  --set serviceMonitor.enabled=true \
  --set serviceMonitor.labels.release=kube-prometheus-stack
```

When `autoscaling.enabled=true`, the backend Deployment omits `replicaCount` and
the HorizontalPodAutoscaler manages the replica count. The ServiceMonitor
requires the Prometheus Operator CRDs in the cluster. Set
`autoscaling.targetMemoryUtilizationPercentage` to a percentage only when
memory-based scaling is desired.

## Enable backups

The backup CronJob uses the pinned image in `backup.image.repository` and
`backup.image.tag`. When `backup.image.tag` is empty it defaults to
`.Chart.AppVersion`. Build and tag the image as described in
[`scripts/backup/README.md`](../scripts/backup/README.md), then enable the
CronJob:

```bash
helm upgrade --install soroscan ./helm-chart \
  --namespace soroscan \
  --set backup.enabled=true \
  --set backup.image.repository=your-registry/soroscan-pg-backup \
  --set backup.image.tag=v1.0.0 \
  --set backup.config.S3_BUCKET=soroscan-backups \
  --set secrets.data.AWS_ACCESS_KEY_ID=your-access-key \
  --set secrets.data.AWS_SECRET_ACCESS_KEY=your-secret-key
```

The CronJob receives `secrets.data` (including the AWS credentials above) and
`backup.config` as environment variables. Trigger a manual run with:

```bash
kubectl create job --from=cronjob/soroscan-pg-backup \
  manual-backup-$(date +%s) -n soroscan
```

## Network policies

Network isolation is opt-in because enabling it changes pod connectivity:

```bash
helm upgrade --install soroscan ./helm-chart \
  --namespace soroscan \
  --set networkPolicy.enabled=true \
  --set networkPolicy.database.cidr=10.0.0.0/8 \
  --set networkPolicy.redis.cidr=10.0.0.0/8
```

Narrow `networkPolicy.database.cidr` and `networkPolicy.redis.cidr` to your
managed database and Redis ranges in production.

## Upgrade and roll back

```bash
helm upgrade soroscan ./helm-chart \
  --namespace soroscan \
  -f my-values.yaml

helm history soroscan --namespace soroscan
helm rollback soroscan 1 --namespace soroscan
```

## Values

| Key | Type | Default | Description |
|-----|------|---------|-------------|
| `nameOverride` | string | `""` | Override the chart name used in resource names and labels. |
| `fullnameOverride` | string | `""` | Override the full release resource name. |
| `image.repository` | string | `soroscan/backend` | Backend, worker, and beat image repository. |
| `image.tag` | string | `v1.0.0` | Pinned image tag; must be non-empty. |
| `image.pullPolicy` | string | `IfNotPresent` | Image pull policy (`Always`, `IfNotPresent`, or `Never`). |
| `imagePullSecrets` | list | `[]` | Image pull secrets (`{name: ...}`) for all pods. |
| `replicaCount` | int | `2` | Backend replicas when autoscaling is disabled. |
| `serviceAccount.create` | bool | `false` | Create a ServiceAccount. |
| `serviceAccount.annotations` | object | `{}` | Annotations added to the ServiceAccount. |
| `serviceAccount.name` | string | `""` | Existing or created ServiceAccount name. |
| `podAnnotations` | object | `{}` | Annotations added to backend, worker, and beat pods. |
| `podSecurityContext.fsGroup` | int | `1000` | Filesystem group ID for pods. |
| `securityContext.allowPrivilegeEscalation` | bool | `false` | Disallow privilege escalation. |
| `securityContext.runAsNonRoot` | bool | `true` | Require non-root containers. |
| `securityContext.runAsUser` | int | `1000` | Container user ID. |
| `securityContext.capabilities.drop` | list | `["ALL"]` | Linux capabilities to drop. |
| `service.type` | string | `ClusterIP` | Service type. |
| `service.port` | int | `80` | Service port. |
| `service.targetPort` | string | `http` | Container port name or number. |
| `service.annotations` | object | `{}` | Annotations added to the Service. |
| `ingress.enabled` | bool | `false` | Create an Ingress resource. |
| `ingress.className` | string | `nginx` | Ingress class name. |
| `ingress.annotations` | object | `{}` | Annotations added to the Ingress. |
| `ingress.hosts` | list | `soroscan.example.com` | Ingress hosts and path rules. |
| `ingress.hosts[].host` | string | `soroscan.example.com` | Hostname for an ingress rule. |
| `ingress.hosts[].paths[].path` | string | `/` | URL path for an ingress rule. |
| `ingress.hosts[].paths[].pathType` | string | `Prefix` | Path matching type (`Exact`, `Prefix`, or `ImplementationSpecific`). |
| `ingress.tls` | list | `[]` | Ingress TLS entries with `secretName` and `hosts`. |
| `config.DEBUG` | string | `"False"` | Django debug mode. |
| `config.ALLOWED_HOSTS` | string | `"*"` | Allowed Django hosts. |
| `config.FRONTEND_BASE_URL` | string | `"https://app.soroscan.example.com"` | Frontend base URL. |
| `config.LOG_FORMAT` | string | `"json"` | Application log format. |
| `config.WEB_CONCURRENCY` | string | `"4"` | Gunicorn worker count. |
| `config.DB_CONNECTIONS_PER_WORKER` | string | `"4"` | Database connections per worker. |
| `config.DB_POOL_MIN_SIZE` | string | `"2"` | Minimum database pool size. |
| `config.DB_POOL_HARD_LIMIT` | string | `"40"` | Hard database pool limit. |
| `config.DB_CONN_MAX_AGE` | string | `"300"` | Database connection max age in seconds. |
| `config.DB_CONNECT_TIMEOUT` | string | `"5"` | Database connect timeout in seconds. |
| `config.SOROBAN_RPC_URL` | string | `"https://soroban-testnet.stellar.org"` | Soroban RPC endpoint. |
| `config.STELLAR_NETWORK_PASSPHRASE` | string | `"Test SDF Network ; September 2015"` | Stellar network passphrase. |
| `config.CORS_ALLOWED_ORIGINS` | string | `""` | Allowed CORS origins. |
| `config.CELERY_TIMEZONE` | string | `"UTC"` | Celery timezone. |
| `config.SENTRY_ENVIRONMENT` | string | `"production"` | Sentry environment name. |
| `config.SENTRY_TRACES_SAMPLE_RATE` | string | `"0.1"` | Sentry trace sample rate. |
| `env` | object | `{}` | Extra environment variables appended to the ConfigMap. |
| `secrets.create` | bool | `true` | Create a Secret from `secrets.data`. |
| `secrets.existingSecret` | string | `""` | Existing Secret name used when `secrets.create=false`. |
| `secrets.data.SECRET_KEY` | string | `"change-me"` | Django secret key. |
| `secrets.data.DATABASE_URL` | string | `"postgresql://user:pass@postgres:5432/soroscan"` | PostgreSQL connection URL. |
| `secrets.data.REDIS_URL` | string | `"redis://redis:6379/0"` | Redis connection URL. |
| `secrets.data.SOROSCAN_CONTRACT_ID` | string | `""` | SoroScan contract ID. |
| `secrets.data.INDEXER_SECRET_KEY` | string | `""` | Indexer secret key. |
| `probes.readiness.path` | string | `/api/events/` | Readiness probe HTTP path. |
| `probes.readiness.initialDelaySeconds` | int | `10` | Readiness probe initial delay. |
| `probes.readiness.periodSeconds` | int | `5` | Readiness probe period. |
| `probes.readiness.timeoutSeconds` | int | `3` | Readiness probe timeout. |
| `probes.readiness.failureThreshold` | int | `3` | Readiness probe failure threshold. |
| `probes.liveness.path` | string | `/api/events/` | Liveness probe HTTP path. |
| `probes.liveness.initialDelaySeconds` | int | `30` | Liveness probe initial delay. |
| `probes.liveness.periodSeconds` | int | `10` | Liveness probe period. |
| `probes.liveness.timeoutSeconds` | int | `3` | Liveness probe timeout. |
| `probes.liveness.failureThreshold` | int | `3` | Liveness probe failure threshold. |
| `resources.requests.cpu` | string | `250m` | Backend CPU request. |
| `resources.requests.memory` | string | `512Mi` | Backend memory request. |
| `resources.limits.cpu` | string | `1000m` | Backend CPU limit. |
| `resources.limits.memory` | string | `1Gi` | Backend memory limit. |
| `celery.workers.high.enabled` | bool | `true` | Deploy the high-priority worker. |
| `celery.workers.high.replicaCount` | int | `1` | High-priority worker replicas. |
| `celery.workers.high.concurrency` | int | `8` | High-priority worker concurrency. |
| `celery.workers.high.queue` | string | `high_priority` | High-priority worker queue. |
| `celery.workers.high.maxTasksPerChild` | int | `1000` | Tasks per child before recycling. |
| `celery.workers.high.resources.requests.cpu` | string | `500m` | High-priority worker CPU request. |
| `celery.workers.high.resources.requests.memory` | string | `1Gi` | High-priority worker memory request. |
| `celery.workers.high.resources.limits.cpu` | string | `2000m` | High-priority worker CPU limit. |
| `celery.workers.high.resources.limits.memory` | string | `2Gi` | High-priority worker memory limit. |
| `celery.workers.default.enabled` | bool | `true` | Deploy the default worker. |
| `celery.workers.default.replicaCount` | int | `1` | Default worker replicas. |
| `celery.workers.default.concurrency` | int | `4` | Default worker concurrency. |
| `celery.workers.default.queue` | string | `default` | Default worker queue. |
| `celery.workers.default.maxTasksPerChild` | int | `1000` | Tasks per child before recycling. |
| `celery.workers.default.resources.requests.cpu` | string | `250m` | Default worker CPU request. |
| `celery.workers.default.resources.requests.memory` | string | `512Mi` | Default worker memory request. |
| `celery.workers.default.resources.limits.cpu` | string | `1000m` | Default worker CPU limit. |
| `celery.workers.default.resources.limits.memory` | string | `1Gi` | Default worker memory limit. |
| `celery.workers.low.enabled` | bool | `true` | Deploy the low-priority worker. |
| `celery.workers.low.replicaCount` | int | `1` | Low-priority worker replicas. |
| `celery.workers.low.concurrency` | int | `4` | Low-priority worker concurrency. |
| `celery.workers.low.queue` | string | `low_priority` | Low-priority worker queue. |
| `celery.workers.low.maxTasksPerChild` | int | `1000` | Tasks per child before recycling. |
| `celery.workers.low.resources.requests.cpu` | string | `250m` | Low-priority worker CPU request. |
| `celery.workers.low.resources.requests.memory` | string | `512Mi` | Low-priority worker memory request. |
| `celery.workers.low.resources.limits.cpu` | string | `1000m` | Low-priority worker CPU limit. |
| `celery.workers.low.resources.limits.memory` | string | `1Gi` | Low-priority worker memory limit. |
| `celery.workers.backfill.enabled` | bool | `true` | Deploy the backfill worker. |
| `celery.workers.backfill.replicaCount` | int | `1` | Backfill worker replicas. |
| `celery.workers.backfill.concurrency` | int | `2` | Backfill worker concurrency. |
| `celery.workers.backfill.queue` | string | `backfill` | Backfill worker queue. |
| `celery.workers.backfill.maxTasksPerChild` | int | `100` | Tasks per child before recycling. |
| `celery.workers.backfill.resources.requests.cpu` | string | `100m` | Backfill worker CPU request. |
| `celery.workers.backfill.resources.requests.memory` | string | `256Mi` | Backfill worker memory request. |
| `celery.workers.backfill.resources.limits.cpu` | string | `500m` | Backfill worker CPU limit. |
| `celery.workers.backfill.resources.limits.memory` | string | `512Mi` | Backfill worker memory limit. |
| `celery.beat.enabled` | bool | `true` | Deploy the Celery beat scheduler. |
| `celery.beat.resources.requests.cpu` | string | `100m` | Beat CPU request. |
| `celery.beat.resources.requests.memory` | string | `256Mi` | Beat memory request. |
| `celery.beat.resources.limits.cpu` | string | `500m` | Beat CPU limit. |
| `celery.beat.resources.limits.memory` | string | `512Mi` | Beat memory limit. |
| `backup.enabled` | bool | `false` | Deploy the PostgreSQL backup CronJob and ConfigMap. |
| `backup.schedule` | string | `0 2 * * *` | Backup CronJob schedule. |
| `backup.image.repository` | string | `soroscan/pg-backup` | Backup image repository. |
| `backup.image.tag` | string | `""` | Pinned backup image tag; empty defaults to `.Chart.AppVersion`. |
| `backup.pullPolicy` | string | `IfNotPresent` | Backup image pull policy. |
| `backup.backoffLimit` | int | `1` | Backup job retry limit. |
| `backup.activeDeadlineSeconds` | int | `3600` | Maximum backup job duration. |
| `backup.successfulJobsHistoryLimit` | int | `7` | Successful backup jobs to retain. |
| `backup.failedJobsHistoryLimit` | int | `3` | Failed backup jobs to retain. |
| `backup.config.S3_BUCKET` | string | `soroscan-backups` | S3 bucket for backups. |
| `backup.config.S3_PREFIX` | string | `pg-backups` | S3 prefix for daily dumps. |
| `backup.config.S3_WAL_PREFIX` | string | `wal-archive` | S3 prefix for WAL archives. |
| `backup.config.AWS_DEFAULT_REGION` | string | `us-east-1` | AWS region. |
| `backup.config.BACKUP_RETENTION_DAYS` | string | `"30"` | Daily backup retention in days. |
| `backup.config.RESTORE_JOBS` | string | `"4"` | Parallel restore jobs. |
| `backup.securityContext.allowPrivilegeEscalation` | bool | `false` | Disallow privilege escalation. |
| `backup.securityContext.runAsNonRoot` | bool | `true` | Require non-root backup containers. |
| `backup.securityContext.runAsUser` | int | `999` | Backup container user ID. |
| `backup.securityContext.capabilities.drop` | list | `["ALL"]` | Linux capabilities to drop. |
| `backup.resources.requests.cpu` | string | `100m` | Backup CPU request. |
| `backup.resources.requests.memory` | string | `128Mi` | Backup memory request. |
| `backup.resources.limits.cpu` | string | `500m` | Backup CPU limit. |
| `backup.resources.limits.memory` | string | `512Mi` | Backup memory limit. |
| `autoscaling.enabled` | bool | `false` | Deploy a HorizontalPodAutoscaler for the backend. |
| `autoscaling.minReplicas` | int | `2` | Minimum HPA replicas. |
| `autoscaling.maxReplicas` | int | `10` | Maximum HPA replicas. |
| `autoscaling.targetCPUUtilizationPercentage` | int or `""` | `70` | Target CPU utilization percentage. |
| `autoscaling.targetMemoryUtilizationPercentage` | int or `""` | `""` | Target memory utilization percentage; empty disables memory scaling. |
| `podDisruptionBudget.enabled` | bool | `false` | Deploy a PodDisruptionBudget for the backend. |
| `podDisruptionBudget.minAvailable` | int or string | `1` | Minimum available backend pods. |
| `serviceMonitor.enabled` | bool | `false` | Deploy a Prometheus Operator ServiceMonitor. |
| `serviceMonitor.interval` | string | `30s` | Scrape interval. |
| `serviceMonitor.scrapeTimeout` | string | `10s` | Scrape timeout. |
| `serviceMonitor.labels` | object | `{}` | Extra labels added to the ServiceMonitor. |
| `networkPolicy.enabled` | bool | `false` | Deploy default-deny plus explicit allow NetworkPolicies. |
| `networkPolicy.namespace` | string | `""` | Policy namespace; empty uses the release namespace. |
| `networkPolicy.appSelector` | object | `{}` | Pod labels selecting application pods. |
| `networkPolicy.backendSelector` | object | `{"component":"backend"}` | Extra labels selecting backend pods for ingress. |
| `networkPolicy.backendSelector.component` | string | `backend` | Component label selecting backend pods. |
| `networkPolicy.backendPort` | int | `8000` | Backend port allowed for ingress. |
| `networkPolicy.ingressNamespaces` | list | `["ingress-nginx","monitoring","kube-system"]` | Namespaces allowed to reach the backend. |
| `networkPolicy.additionalIngress` | list | `[]` | Extra raw ingress rules appended to the backend policy. |
| `networkPolicy.dnsNamespace` | string | `kube-system` | Namespace hosting cluster DNS. |
| `networkPolicy.dnsPort` | int | `53` | DNS port allowed for egress. |
| `networkPolicy.database.enabled` | bool | `true` | Allow PostgreSQL egress. |
| `networkPolicy.database.port` | int | `5432` | PostgreSQL port. |
| `networkPolicy.database.cidr` | string | `0.0.0.0/0` | PostgreSQL CIDR. |
| `networkPolicy.redis.enabled` | bool | `true` | Allow Redis egress. |
| `networkPolicy.redis.port` | int | `6379` | Redis port. |
| `networkPolicy.redis.cidr` | string | `0.0.0.0/0` | Redis CIDR. |
| `networkPolicy.egress.except` | list | `["169.254.169.254/32"]` | CIDRs excluded from generated `ipBlock` egress rules. |
| `networkPolicy.egress.additional` | list | HTTPS `443` and HTTP `80` egress | Extra raw egress rules. |
