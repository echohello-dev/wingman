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

Write the values you need to a file. Secrets are the only part you have to
supply, everything else has a working default.

```yaml
# values.yaml
image:
  tag: "1.1.0"

secrets:
  slackBotToken: xoxb-...
  slackAppToken: xapp-...
  slackSigningSecret: ...
  openRouterApiKey: sk-or-...
  piRuntimeToken: replace-with-a-random-local-secret
  postgresPassword: replace-with-a-random-local-secret
```

Generate the two random values rather than typing them by hand:

```bash
openssl rand -hex 24
```

Install the chart into its own namespace:

```bash
helm upgrade --install wingman deploy/kubernetes/wingman \
  --namespace wingman --create-namespace \
  --values values.yaml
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

Every value under `secrets` lands in a Kubernetes Secret named
`wingman-secrets`. The backend, the bot and the runtime all read it, so the
Slack bot token and the runtime token reach the processes that need them.

| Value | Needed by | Notes |
|-------|-----------|-------|
| `secrets.slackBotToken` | bot, runtime | The `xoxb-` token. The runtime posts the replies. |
| `secrets.slackAppToken` | bot | The `xapp-` token for Socket Mode. |
| `secrets.slackSigningSecret` | backend | Verifies the Slack request signatures. |
| `secrets.openRouterApiKey` | backend, runtime | Or `secrets.openAIApiKey`, not both. |
| `secrets.piRuntimeToken` | backend, runtime | The same value in both. The backend and the runtime authenticate each other with it. |
| `secrets.postgresPassword` | postgres | Only used when `postgres.enabled` is true. |
| `secrets.databaseUrl` | backend, bot | Only used when `postgres.enabled` is false. |

Two things to know about how Helm handles these values. The chart renders the
Secret from plain text, and Helm stores every value it renders in the release
secret in the namespace. Anyone who can read the release secret can read the
tokens. For anything beyond a trial install, keep the values out of Helm
entirely and let a secret manager own them. Sealed Secrets, the External
Secrets Operator and the Secrets Store CSI Driver all work, and the chart
leaves the existing `wingman-secrets` Secret alone if you create it yourself
first and turn `serviceAccount` management off.

Rotate a token by updating the Secret and restarting the pods that read it:

```bash
helm upgrade wingman deploy/kubernetes/wingman --namespace wingman --reuse-values \
  --set secrets.slackBotToken=xoxb-...
kubectl --namespace wingman rollout restart deploy/wingman-bot deploy/wingman-runtime
```

The database password is embedded in the connection URL, so keep it to URL
safe characters. `openssl rand -hex 24` gives you a safe value.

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
| Secrets | A `.env` file | A Kubernetes Secret, or a secret manager |
| Storage | Named volumes | Persistent volume claims |
| Updates | `docker compose pull` and `up` | `helm upgrade` |
| Scaling | One container per service | `replicaCount` per component |
| Database | Always in the stack | Optional, managed services supported |

The Compose file is the quicker path for a trial. The chart pays off when the
bot needs to survive a node restart, when the dashboard and the bot need
separate scaling, or when the environment already runs everything else on
Kubernetes.
