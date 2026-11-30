{{/*
Chart name, overridable with nameOverride.
*/}}
{{- define "wingman.name" -}}
{{- default .Chart.Name .Values.nameOverride | trunc 63 | trimSuffix "-" -}}
{{- end -}}

{{/*
Fully qualified release name.
*/}}
{{- define "wingman.fullname" -}}
{{- if .Values.fullnameOverride -}}
{{- .Values.fullnameOverride | trunc 63 | trimSuffix "-" -}}
{{- else -}}
{{- $name := default .Chart.Name .Values.nameOverride -}}
{{- if contains $name .Release.Name -}}
{{- .Release.Name | trunc 63 | trimSuffix "-" -}}
{{- else -}}
{{- printf "%s-%s" .Release.Name $name | trunc 63 | trimSuffix "-" -}}
{{- end -}}
{{- end -}}
{{- end -}}

{{- define "wingman.chart" -}}
{{- printf "%s-%s" .Chart.Name .Chart.Version | replace "+" "_" | trunc 63 | trimSuffix "-" -}}
{{- end -}}

{{- define "wingman.selectorLabels" -}}
app.kubernetes.io/name: {{ include "wingman.name" . }}
app.kubernetes.io/instance: {{ .Release.Name }}
{{- end -}}

{{- define "wingman.labels" -}}
helm.sh/chart: {{ include "wingman.chart" . }}
{{ include "wingman.selectorLabels" . }}
app.kubernetes.io/version: {{ .Chart.AppVersion | quote }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
{{- end -}}

{{- define "wingman.serviceAccountName" -}}
{{- if .Values.serviceAccount.create -}}
{{- default (include "wingman.fullname" .) .Values.serviceAccount.name -}}
{{- else -}}
{{- default "default" .Values.serviceAccount.name -}}
{{- end -}}
{{- end -}}

{{/*
Image reference for one of the Wingman services.
Usage: include "wingman.image" (dict "context" . "service" "backend")
*/}}
{{- define "wingman.image" -}}
{{- $context := .context -}}
{{- $tag := default $context.Chart.AppVersion $context.Values.image.tag -}}
{{- printf "%s/%s/%s:%s" $context.Values.image.registry $context.Values.image.repository .service $tag -}}
{{- end -}}

{{/*
Connection URL for PostgreSQL. Falls back to the supplied URL when the
in-cluster database is disabled.
*/}}
{{- define "wingman.databaseUrl" -}}
{{- if .Values.postgres.enabled -}}
{{- printf "postgresql://%s:%s@%s-postgres:%d/%s" .Values.postgres.user .Values.secrets.postgresPassword (include "wingman.fullname" .) (int .Values.postgres.service.port) .Values.postgres.database -}}
{{- else -}}
{{- required "secrets.databaseUrl is required when postgres.enabled is false" .Values.secrets.databaseUrl -}}
{{- end -}}
{{- end -}}

{{/*
Host of the Chroma vector store.
*/}}
{{- define "wingman.chromaHost" -}}
{{- if .Values.chroma.enabled -}}
{{- printf "%s-chroma" (include "wingman.fullname" .) -}}
{{- else -}}
{{- required "config.chromaHost is required when chroma.enabled is false" .Values.config.chromaHost -}}
{{- end -}}
{{- end -}}

{{/*
Port of the Chroma vector store.
*/}}
{{- define "wingman.chromaPort" -}}
{{- if .Values.chroma.enabled -}}
{{- .Values.chroma.service.port -}}
{{- else -}}
{{- required "config.chromaPort is required when chroma.enabled is false" .Values.config.chromaPort -}}
{{- end -}}
{{- end -}}

{{/*
URL of the Pi Durable runtime, used by the backend and the bot.
*/}}
{{- define "wingman.runtimeUrl" -}}
{{- printf "http://%s-runtime:%d" (include "wingman.fullname" .) (int .Values.runtime.service.port) -}}
{{- end -}}
