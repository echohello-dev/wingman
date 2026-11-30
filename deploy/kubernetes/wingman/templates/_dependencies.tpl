{{/*
Init container that holds the backend and the bot until PostgreSQL and Chroma
accept connections, matching the depends_on conditions in compose.yaml.
*/}}
{{- define "wingman.dependencyWait" -}}
- name: wait-for-dependencies
  image: {{ .Values.dependencyWait.image }}
  command:
    - sh
    - -c
    - |
      {{- if .Values.postgres.enabled }}
      until nc -z -w 2 {{ include "wingman.fullname" . }}-postgres {{ .Values.postgres.service.port }}; do sleep 2; done
      {{- end }}
      {{- if .Values.chroma.enabled }}
      until nc -z -w 2 {{ include "wingman.chromaHost" . }} {{ include "wingman.chromaPort" . }}; do sleep 2; done
      {{- end }}
{{- end -}}
