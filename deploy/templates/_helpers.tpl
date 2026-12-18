{{- define "iha.labels" -}}
app.kubernetes.io/name: {{ .Chart.Name }}
app.kubernetes.io/instance: {{ .Release.Name }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
app.kubernetes.io/version: {{ .Chart.AppVersion | quote }}
helm.sh/chart: {{ printf "%s-%s" .Chart.Name .Chart.Version | replace "+" "_" }}
{{- end -}}

{{- define "iha.image" -}}
{{- if not (regexMatch "^[a-z0-9][a-z0-9.:/_-]+@sha256:[a-f0-9]{64}$" .) -}}
{{- fail "Enabled jobs require a fully qualified image pinned by SHA-256 digest" -}}
{{- end -}}
{{- . | quote -}}
{{- end -}}

{{- define "iha.jobSecurity" -}}
allowPrivilegeEscalation: false
readOnlyRootFilesystem: true
capabilities:
  drop: ["ALL"]
{{- end -}}
