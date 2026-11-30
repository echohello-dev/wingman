# Run Wingman with Docker Compose

This guide starts Wingman on a single machine. You need Git, Docker with the
Compose plugin, permission to install a Slack app in your workspace, and an
OpenAI API key for document indexing and retrieval. You can use OpenAI or
OpenRouter for answer generation. Run the commands from the repository root.

## Set up the Slack app

Create a workspace app from scratch in [Slack app settings](https://api.slack.com/apps).
The [Terraform guide](terraform.md) covers managing the same app configuration
as code.

1. In **OAuth & Permissions**, add these bot token scopes:
   `app_mentions:read`, `channels:history`, `channels:read`, `chat:write`,
   `commands`, `im:history`, `im:read`, `im:write`, `reactions:read`, and
   `users:read`.
2. Enable [Socket Mode](https://docs.slack.dev/apis/events-api/using-socket-mode/).
   Generate an app-level token with the `connections:write` scope.
3. Enable **Event Subscriptions** and subscribe to the bot events
   `app_mention`, `message.im`, and `reaction_added`.
4. In **App Home**, enable the **Messages Tab** and allow users to send messages.
   To use `/wingman`, enable interactivity and add the command in **Slash Commands**.
5. Install the app to the workspace. Copy the bot token from **OAuth & Permissions**
   and the signing secret from **Basic Information**.

## Configure Wingman

```bash
git clone https://github.com/echohello-dev/wingman.git
cd wingman
(umask 077 && cp .env.example .env)
```

Set these values in `.env` and keep the file private.

| Variable | Value |
| --- | --- |
| `SLACK_BOT_TOKEN` | The installed app's bot token starting with `xoxb-` |
| `SLACK_APP_TOKEN` | The app-level Socket Mode token starting with `xapp-` |
| `SLACK_SIGNING_SECRET` | The signing secret from **Basic Information** |
| `PI_RUNTIME_TOKEN` | A shared secret for Wingman and Pi Durable. Generate it with `openssl rand -hex 32`. |

| Answer provider | Credentials and model |
| --- | --- |
| OpenRouter | Set `OPENROUTER_API_KEY` and keep `LLM_MODEL=openai/gpt-4.1`. Set `OPENAI_API_KEY` for indexing and retrieval. |
| OpenAI | Set `OPENAI_API_KEY`, clear the example `OPENROUTER_API_KEY`, and set `LLM_MODEL=gpt-4.1`. The same OpenAI key serves both purposes. |

The runtime selects OpenRouter when `OPENROUTER_API_KEY` is set, unless you
set `PI_PROVIDER` explicitly. Indexing and retrieval use the OpenAI embeddings
endpoint independently of that choice. Other runtime providers are covered in
[Pi Durable configuration](pi-runtime.md#run-with-docker).

Compose loads the root `.env` into the backend, bot, runtime and frontend
containers. Keep access to the file and Docker host limited to trusted
operators. Bare `docker compose config` prints the resolved environment, so
use `docker compose config --quiet` to validate the file without printing
credential values. After editing credentials, rerun the startup commands
below in order so Compose recreates the affected containers with the new values.

Keep the example's Compose addresses for PostgreSQL and Chroma. Compose sets
`PI_RUNTIME_URL` to the internal runtime address. Before starting, check that
ports 3000, 5432, 8000, and 8001 are free on the host.

## Start and check the stack

Start the backend and dashboard first. Compose also starts PostgreSQL, Chroma,
and Pi Durable. The backend entrypoint runs database migrations before serving
requests.

```bash
docker compose up -d --build frontend
docker compose ps
curl -fsS http://localhost:8000/health
```

Wait for the health endpoint to return `{"status":"healthy"}`, then start the
Slack bot. The bot uses the same migration entrypoint, so starting it after the
backend avoids two processes upgrading a fresh database at once.

```bash
docker compose up -d bot
docker compose logs --tail 50 bot runtime
```

Open the [dashboard](http://localhost:3000) or [API documentation](http://localhost:8000/docs)
on the Docker host. To check Slack delivery, send the app a direct message or
invite it to a channel and mention it. Pi Durable generates and sends the reply.

If the health check fails, run `docker compose logs --tail 50 backend runtime postgres chroma`.
If the dashboard loads but cannot reach the API, check that it can reach
`http://localhost:8000` from the browser. If the bot cannot connect, check its
logs and confirm Socket Mode is enabled and both tokens belong to the same app.

## Stop Wingman

```bash
docker compose down
```

This keeps the named volumes for PostgreSQL, Chroma, and Pi Durable. Adding
`--volumes` deletes those volumes and their saved data.

See [local development](local-development.md) for running services from source and
[Kubernetes deployment](kubernetes.md) for the Helm chart.
