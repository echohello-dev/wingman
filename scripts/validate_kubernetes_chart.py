#!/usr/bin/env python3
"""Validate the Wingman Helm chart.

Every check runs offline. ``helm lint`` and ``helm template`` are local, and
the rendered manifests are checked against the Kubernetes JSON schemas bundled
with ``kubernetes-validate``. No cluster, Slack workspace or model provider is
needed.

Usage:
    mise run validate-kubernetes
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import yaml
from kubernetes_validate import ValidationError, validate

REPO_ROOT = Path(__file__).resolve().parent.parent
CHART_DIR = REPO_ROOT / "deploy" / "kubernetes" / "wingman"

# The chart must stay valid across a spread of cluster versions.
SCHEMA_VERSIONS = ("1.29.0", "1.31.0", "1.35.0")

RELEASE = "wingman"

# An empty kubeconfig keeps helm away from any reachable API server. The chart
# is checked without a cluster, so nothing may reach one.
OFFLINE_KUBECONFIG = Path(os.devnull)


class Failure(Exception):
    """A check that did not pass."""


def pass_check(description: str) -> None:
    print(f"  ok    {description}")


def helm(*arguments: str, check: bool = True) -> subprocess.CompletedProcess:
    environment = {**os.environ, "KUBECONFIG": str(OFFLINE_KUBECONFIG)}
    result = subprocess.run(["helm", *arguments], capture_output=True, text=True, env=environment)
    if check and result.returncode != 0:
        raise Failure(f"helm {' '.join(arguments)} failed:\n{result.stderr.strip()}")
    return result


def render(chart: Path = CHART_DIR, *values: str) -> list[dict]:
    """Render the chart and return the parsed documents."""
    arguments = ["template", RELEASE, str(chart)]
    for value in values:
        arguments += ["--set", value]
    result = helm(*arguments, check=False)
    if result.returncode != 0:
        raise Failure(f"helm template failed:\n{result.stderr.strip()}")
    return [document for document in yaml.safe_load_all(result.stdout) if document]


def of_kind(documents: list[dict], kind: str) -> list[dict]:
    return [document for document in documents if document.get("kind") == kind]


def names_of(documents: list[dict], kind: str) -> set[str]:
    return {document["metadata"]["name"] for document in of_kind(documents, kind)}


def containers(document: dict) -> list[dict]:
    return document["spec"]["template"]["spec"]["containers"]


def require(condition: bool, description: str) -> None:
    if not condition:
        raise Failure(description)


def check_schemas(documents: list[dict], description: str) -> None:
    """Validate every document against the bundled Kubernetes schemas."""
    for version in SCHEMA_VERSIONS:
        for document in documents:
            try:
                validate(document, desired_version=version, strict=True)
            except ValidationError as error:
                raise Failure(
                    f"{description} failed schema validation on Kubernetes {version}: "
                    f"{document.get('kind')}/{document.get('metadata', {}).get('name')}: {error}"
                ) from error
    pass_check(f"{description} validates against Kubernetes {', '.join(SCHEMA_VERSIONS)}")


def check_full_install(documents: list[dict]) -> None:
    """Check a full install with the in-cluster database and vector store."""
    require(
        of_kind(documents, "ServiceAccount") != [], "the service account is missing"
    )
    require(of_kind(documents, "Secret") != [], "the secret is missing")
    require(of_kind(documents, "ConfigMap") != [], "the config map is missing")

    require(len(of_kind(documents, "Deployment")) == 5, "expected five deployments")
    require(len(of_kind(documents, "Service")) == 5, "expected five services")
    require(
        len(of_kind(documents, "PersistentVolumeClaim")) == 2,
        "expected two persistent volume claims",
    )
    require(len(of_kind(documents, "StatefulSet")) == 1, "expected one stateful set")

    for name in ("wingman-runtime", "wingman-backend", "wingman-bot", "wingman-frontend"):
        require(name in names_of(documents, "Deployment"), f"the {name} deployment is missing")
    require("wingman-postgres" in names_of(documents, "StatefulSet"), "the postgres stateful set is missing")
    require("wingman-chroma" in names_of(documents, "Deployment"), "the chroma deployment is missing")
    require(
        "wingman-bot" not in names_of(documents, "Service"),
        "the bot runs in socket mode and must not publish a service",
    )

    images = {
        container["image"]
        for document in documents
        if document.get("kind") == "Deployment"
        for container in containers(document)
    }
    for image in (
        "ghcr.io/echohello-dev/wingman/runtime:1.1.0",
        "ghcr.io/echohello-dev/wingman/backend:1.1.0",
        "ghcr.io/echohello-dev/wingman/frontend:1.1.0",
    ):
        require(image in images, f"the {image} image is missing")

    secret = of_kind(documents, "Secret")[0]
    for key in (
        "SLACK_BOT_TOKEN",
        "SLACK_APP_TOKEN",
        "SLACK_SIGNING_SECRET",
        "OPENROUTER_API_KEY",
        "PI_RUNTIME_TOKEN",
        "DATABASE_URL",
    ):
        require(key in secret["stringData"], f"the secret is missing {key}")
    require(
        secret["stringData"]["DATABASE_URL"]
        == "postgresql://wingman:@wingman-postgres:5432/wingman",
        "the secret does not point at the in-cluster database",
    )

    config = of_kind(documents, "ConfigMap")[0]
    require(config["data"]["PI_RUNTIME_URL"] == "http://wingman-runtime:8002", "the runtime URL is wrong")
    require(config["data"]["CHROMA_HOST"] == "wingman-chroma", "the chroma host is wrong")
    for key in ("SLACK_BOT_TOKEN", "SLACK_APP_TOKEN", "SLACK_SIGNING_SECRET", "OPENROUTER_API_KEY", "PI_RUNTIME_TOKEN"):
        require(key not in config["data"], f"{key} must not be in the config map")

    deployments = {document["metadata"]["name"]: document for document in of_kind(documents, "Deployment")}
    bot = containers(deployments["wingman-bot"])[0]
    require(bot.get("command") == ["python", "run_bot.py"], "the bot does not run the socket mode entrypoint")
    for name in ("wingman-backend", "wingman-bot"):
        pod_spec = deployments[name]["spec"]["template"]["spec"]
        init_containers = [entry["name"] for entry in pod_spec.get("initContainers", [])]
        require(
            "wait-for-dependencies" in init_containers,
            f"{name} does not wait for the database and the vector store",
        )

    backend = containers(deployments["wingman-backend"])[0]
    probes = {probe.get("httpGet", {}).get("path") for probe in (backend.get("readinessProbe"), backend.get("livenessProbe"))}
    require("/health" in probes, "the backend has no health probe")

    frontend = containers(deployments["wingman-frontend"])[0]
    environment = {entry["name"]: entry.get("value") for entry in frontend.get("env", [])}
    require(
        environment.get("HOSTNAME") == "0.0.0.0",
        "the frontend must bind every interface, not just the pod address",
    )
    require(
        environment.get("PORT") == "3000",
        "the frontend port must match the container port",
    )
    frontend_probes = {
        probe.get("httpGet", {}).get("path")
        for probe in (frontend.get("readinessProbe"), frontend.get("livenessProbe"))
    }
    require("/" in frontend_probes, "the frontend has no health probe")

    for name in ("wingman-runtime", "wingman-frontend"):
        container = containers(deployments[name])[0]
        security = container.get("securityContext", {})
        require(
            security.get("runAsNonRoot") is True and isinstance(security.get("runAsUser"), int),
            f"{name} must run as a named non-root user with a numeric id",
        )


def main() -> int:
    global OFFLINE_KUBECONFIG

    chart = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else CHART_DIR
    if not (chart / "Chart.yaml").is_file():
        print(f"No chart found at {chart}", file=sys.stderr)
        return 1
    if shutil.which("helm") is None:
        print("helm is required to validate the chart", file=sys.stderr)
        return 1
    with tempfile.TemporaryDirectory() as workdir:
        OFFLINE_KUBECONFIG = Path(workdir) / "kubeconfig"
        OFFLINE_KUBECONFIG.write_text("")
        return run_checks(chart)


def run_checks(chart: Path) -> int:
    print(f"Wingman Helm chart validation ({chart})")

    print("\n1. Lint")
    helm("lint", "--strict", str(chart))
    pass_check("helm lint --strict")

    print("\n2. Render the default install")
    documents = render(chart)
    pass_check(f"helm template rendered {len(documents)} documents")

    print("\n3. Validate the manifests against the Kubernetes schemas")
    check_schemas(documents, "the default install")

    print("\n4. Check the default manifests")
    check_full_install(documents)
    pass_check("the default install wires every component")

    print("\n5. Render the install with external dependencies")
    external = render(
        chart,
        "postgres.enabled=false",
        "chroma.enabled=false",
        "secrets.databaseUrl=postgresql://user:pass@db.example.com:5432/wingman",
        "config.chromaHost=chroma.example.com",
        "config.chromaPort=8443",
    )
    check_schemas(external, "the external install")
    require(of_kind(external, "StatefulSet") == [], "the in-cluster database must be gone")
    require(
        "wingman-chroma" not in names_of(external, "Deployment"),
        "the in-cluster vector store must be gone",
    )
    for document in of_kind(external, "Deployment"):
        pod_spec = document["spec"]["template"]["spec"]
        require(
            pod_spec.get("initContainers", []) == [],
            f"{document['metadata']['name']} must not wait for an in-cluster dependency",
        )
    secret = of_kind(external, "Secret")[0]
    require(
        secret["stringData"]["DATABASE_URL"]
        == "postgresql://user:pass@db.example.com:5432/wingman",
        "the secret does not use the supplied database URL",
    )
    config = of_kind(external, "ConfigMap")[0]
    require(config["data"]["CHROMA_HOST"] == "chroma.example.com", "the config map ignores the chroma host")
    pass_check("the external install drops the in-cluster dependencies")

    print("\n6. Check that the missing secrets are reported")
    secret = of_kind(documents, "Secret")[0]
    reported = secret["metadata"]["annotations"]["wingman.dev/missing-secrets"]
    for name in (
        "secrets.slackBotToken",
        "secrets.slackAppToken",
        "secrets.slackSigningSecret",
        "secrets.piRuntimeToken",
        "secrets.openRouterApiKey",
        "secrets.postgresPassword",
    ):
        require(name in reported.split(","), f"the release does not report {name} as missing")
    complete = render(
        chart,
        "secrets.slackBotToken=xoxb-fixture",
        "secrets.slackAppToken=xapp-fixture",
        "secrets.slackSigningSecret=fixture",
        "secrets.piRuntimeToken=fixture",
        "secrets.openRouterApiKey=sk-or-fixture",
        "secrets.postgresPassword=fixture",
    )
    reported = of_kind(complete, "Secret")[0]["metadata"]["annotations"]["wingman.dev/missing-secrets"]
    require(reported == "", f"the release still reports missing secrets: {reported}")
    pass_check("the release reports every secret that is still missing")

    print("\n7. Refuse to render without a database URL")
    result = helm(
        "template", RELEASE, str(chart), "--set", "postgres.enabled=false", check=False
    )
    require(result.returncode != 0, "the chart rendered without a database URL")
    require(
        "databaseUrl is required" in result.stderr,
        "the chart did not explain which value is missing",
    )
    pass_check("the chart refuses to render without a database URL")

    print("\n8. Prove the checks fail on a broken chart")
    with tempfile.TemporaryDirectory() as workdir:
        broken = Path(workdir) / "broken"
        shutil.copytree(chart, broken)
        with (broken / "templates" / "backend.yaml").open("a") as handle:
            handle.write("\n{{ this is not a template }}\n")
        result = helm("template", RELEASE, str(broken), check=False)
        require(result.returncode != 0, "a broken template rendered without an error")
        pass_check("a broken template fails the render")

        without_bot = Path(workdir) / "without-bot"
        shutil.copytree(chart, without_bot)
        (without_bot / "templates" / "bot.yaml").write_text("")
        result = helm("template", RELEASE, str(without_bot), check=False)
        require(result.returncode == 0, "the chart without a bot did not render")
        try:
            check_full_install([d for d in yaml.safe_load_all(result.stdout) if d])
        except Failure:
            pass_check("the manifest checks catch a missing bot deployment")
        else:
            raise Failure("the manifest checks accepted a missing bot deployment")

    print("\nAll chart checks passed.")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Failure as failure:
        print(f"\n  FAIL  {failure}", file=sys.stderr)
        sys.exit(1)
