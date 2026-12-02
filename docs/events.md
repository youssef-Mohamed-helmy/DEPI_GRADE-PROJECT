# WebSocket Event Contract

Source of truth: `TEAM_INTEGRATION_CONTRACT_v1.1` Section 7.

## Endpoint
`ws://127.0.0.1:8000/ws/runs/{run_id}`

## Event envelope
Every event uses these exact fields:

| Field   | Type            | Rule |
|---------|-----------------|------|
| ts      | integer         | Unix timestamp in seconds |
| run_id  | string          | Exact run ID returned by POST /runs |
| tool_id | string or null  | Tool ID for tool events; null for run-wide completion events |
| type    | string          | One of: log, status, artifact, done, error |
| level   | string          | One of: info, warning, error |
| message | string          | Human-readable text; for artifact, the artifact-relative name |

Example:
```json
{
  "ts": 1796167615,
  "run_id": "r_123",
  "tool_id": "file_encryptor",
  "type": "log",
  "level": "info",
  "message": "Created one encrypted test copy"
}