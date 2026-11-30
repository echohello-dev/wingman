# Kubernetes deployment

Wingman ships a Helm chart for self-hosted Kubernetes installs. The chart
renders the same processes as the Docker Compose stack, so a cluster gives you
rolling restarts, health probes and independent scaling for the bot.

## What the chart deploys

| Component | Workload | Purpose |
|-----------|----------|---------|
| `wingman-runtime` | Deployment, Service, PVC | Pi Durable runtime. Owns the persisted agent sessions and posts the Slack replies. |
| `wingman-backend` | Deployment, Service | FastAPI backend. Serves the REST API and feeds the dashboard. |
| `wingman-bot` | Deployment | Slack bot. Runs in Socket Mode, so it needs outbound access to Slack and no Service. |
| `wingman-frontend` | Deployment, Service | Next.js dashboard. |
| `wingman-postgres` | StatefulSet, Service | Conversation and document storage. Optional. |
| `wingman-chroma` | Deployment, Service, PVC | Chroma vector store. Optional. |

The backend and the bot share the backend image and the same secrets, matching
the two entrypoints in the Compose file. Both wait for PostgreSQL and Chroma
before they start, which mirrors the `depends_on` conditions in
`compose.yaml`.

## Prerequisites

- Helm 3.
- Kubernetes 1.25 or newer. The chart declares `kubeVersion: ">=1.25.0-0"`, and
  the manifests are checked against the schemas for 1.29, 1.31 and 1.35.
- A Kubernetes cluster with a default StorageClass, so the persistent volume
  claims bind. Set `runtime.persistence.storageClass` to pick a different one.
- The three images in a registry your cluster can pull from. The build
  workflow publishes them to `ghcr.io/echohello-dev/wingman` as `backend`,
  `frontend` and `runtime`. Set `image.registry` and `image.repository` to use
  your own.
- A Slack app with the bot token, the app token and the signing secret. See
  [SETUP.md](SETUP.md) and [slack-auth.md](slack-auth.md).

## Install

Keep your values file outside the checkout and restrict access to your user
account. The example uses OpenRouter for answers and OpenAI for embeddings.

```yaml
# /path/to/private-values.yaml
image:
  tag: "1.1.0"

secrets:
  slackBotToken: xoxb-...
  slackAppToken: xapp-...
  slackSigningSecret: ...
  openRouterApiKey: sk-or-...
  openAIApiKey: sk-...
  piRuntimeToken: replace-with-a-random-local-secret
  postgresPassword: replace-with-a-random-local-secret
```

Run this command twice to generate separate values for `piRuntimeToken` and
`postgresPassword`.

```bash
openssl rand -hex 24
```

Install the chart into its own namespace:

```bash
helm upgrade --install wingman deploy/kubernetes/wingman \
  --namespace wingman --create-namespace \
  --values /path/to/private-values.yaml
```

Watch the rollout and check the API:

```bash
kubectl --namespace wingman rollout status deploy/wingman-backend
kubectl --namespace wingman rollout status deploy/wingman-bot
kubectl --namespace wingman rollout status deploy/wingman-runtime
kubectl --namespace wingman port-forward svc/wingman-backend 8000
curl http://localhost:8000/health
```

The bot answers in Slack once its rollout finishes, through a DM, a mention or
the `/wingman` command.

## Secrets

The chart renders a Kubernetes Secret named `wingman-secrets` for the release
above. The backend, bot, runtime and bundled PostgreSQL pods load its keys as
environment variables.

| Value | Needed by | Notes |
|-------|-----------|-------|
| `secrets.slackBotToken` | backend, bot, runtime | The `xoxb-` token. The runtime posts the replies. |
| `secrets.slackAppToken` | bot | The `xapp-` token for Socket Mode. |
| `secrets.slackSigningSecret` | backend, bot | Configures Slack Bolt request verification. |
| `secrets.openRouterApiKey` | runtime | Selects OpenRouter for answer generation when set. |
| `secrets.openAIApiKey` | backend, bot, runtime | Used for embeddings and for answer generation when OpenAI is selected. |
| `secrets.piRuntimeToken` | backend, bot, runtime | Shared bearer token for requests to the runtime. |
| `secrets.postgresPassword` | postgres | Only used when `postgres.enabled` is true. |
| `secrets.databaseUrl` | backend, bot | Only used when `postgres.enabled` is false. |

To use OpenAI for answers as well as embeddings, omit `secrets.openRouterApiKey`
and set `config.llmModel` to `gpt-4.1`.

Helm 3 stores supplied values in its release Secrets by default, including
values from earlier revisions. Restrict access to both the application's Secret
and the Helm release history. Keep the private values file and rendered manifests
out of source control and shared logs. The chart manages its own Secret even
when `serviceAccount.create` is false. Using an externally managed Secret
requires changing the chart. See [Helm release storage](https://helm.sh/docs/v3/topics/advanced/#storage-backends).

To rotate Slack, provider or runtime credentials, update the private values
file, upgrade the release and restart the deployments to load the new values.
A shared runtime token change can briefly interrupt requests during the rollout.

```bash
helm upgrade wingman deploy/kubernetes/wingman --namespace wingman \
  --values /path/to/private-values.yaml
kubectl --namespace wingman rollout restart \
  deploy/wingman-backend deploy/wingman-bot deploy/wingman-runtime
```

The bundled database password is embedded in the connection URL, so use
URL-safe characters. For an existing database, coordinate the role password
change in PostgreSQL with the Helm values update. The bundled image reads
`POSTGRES_PASSWORD` when initialising an empty data directory. See the
[PostgreSQL image documentation](https://hub.docker.com/_/postgres#environment-variables).

## External database and vector store

Turn off the in-cluster PostgreSQL and Chroma to use managed services. The
chart drops both workloads and waits for nothing.

```yaml
postgres:
  enabled: false
chroma:
  enabled: false

secrets:
  databaseUrl: postgresql://wingman:secret@db.example.com:5432/wingman

config:
  chromaHost: chroma.example.com
  chromaPort: 8443
```

The chart refuses to render when `postgres.enabled` is false and
`secrets.databaseUrl` is missing, so a half-configured install fails at
`helm template` time rather than at runtime.

## Ingress and the dashboard API URL

The dashboard calls the API from the browser, so the API has to be reachable
at an origin the browser can open. `frontend.publicApiUrl` sets the URL the
dashboard uses.

```yaml
ingress:
  enabled: true
  className: nginx
  hosts:
    - host: wingman.example.com
      paths:
        - path: /api
          pathType: Prefix
          service: backend
        - path: /health
          pathType: Prefix
          service: backend
        - path: /
          pathType: Prefix
          service: frontend

frontend:
  publicApiUrl: "https://wingman.example.com"
```

Next.js compiles `NEXT_PUBLIC_API_URL` into the browser bundle when the image
is built. The images published by the build workflow carry
`http://localhost:8000`, so the dashboard cannot reach the API until you
build the frontend image for your own origin:

```bash
docker build --build-arg NEXT_PUBLIC_API_URL=https://wingman.example.com \
  --tag registry.example.com/wingman/frontend:1.1.0 ./frontend
docker push registry.example.com/wingman/frontend:1.1.0
```

Set `image.registry` and `image.repository` to pull it. The chart also passes
`frontend.publicApiUrl` to the container as an environment variable, which
covers the server side rendering.

## Upgrade

```bash
helm upgrade wingman deploy/kubernetes/wingman --namespace wingman --reuse-values
```

Keep the values file and pass it again instead of `--reuse-values` when you
want to change settings. The chart version and the application version move
separately. `image.tag` picks the application images, the `version` in
`Chart.yaml` tracks the chart itself.

## Uninstall

```bash
helm uninstall wingman --namespace wingman
```

The persistent volume claims survive the uninstall, because the data is worth
more than the release. Delete them by hand when you want the data gone:

```bash
kubectl --namespace wingman delete pvc wingman-runtime-data wingman-chroma-data
```

## Validating the chart locally

The chart has a check that runs without a cluster, a Slack workspace or a model
provider:

```bash
mise run validate-kubernetes
```

It lints the chart, renders it, validates every rendered manifest against the
Kubernetes schemas, checks that the components are wired together, and proves
that the checks fail when the chart is broken.

## Differences from Docker Compose

| | Docker Compose | Kubernetes |
|---|---|---|
| Secrets | A `.env` file | A chart-managed Kubernetes Secret |
| Storage | Named volumes | Persistent volume claims |
| Updates | `docker compose pull` and `up` | `helm upgrade` |
| Scaling | One container per service | `replicaCount` per component |
| Database | Always in the stack | Optional, managed services supported |

The Compose file is the quicker path for a trial. The chart pays off when the
bot needs to survive a node restart, when the dashboard and the bot need
separate scaling, or when the environment already runs everything else on
Kubernetes.
