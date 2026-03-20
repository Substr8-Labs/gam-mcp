# GAM MCP Server

Model Context Protocol server for GAM memory operations.

## Tools

| Tool | Description |
|------|-------------|
| `memory_store` | Store a memory with auto-salience scoring |
| `memory_search` | Hybrid search with attention ranking |

## Quick Start

```bash
# Set environment
export GAM_API_KEY="your-tenant-api-key"
export GAM_API_URL="https://gam-service-production.up.railway.app"

# Run in stdio mode (for MCP clients)
python3 gam_mcp_server.py

# Run in HTTP mode (for testing)
python3 gam_mcp_server.py --http --port 8092
```

## Configuration

| Variable | Default | Description |
|----------|---------|-------------|
| `GAM_API_URL` | `https://gam-service-production.up.railway.app` | GAM API endpoint |
| `GAM_API_KEY` | (required) | Tenant API key |
| `GAM_MCP_LOG_LEVEL` | `INFO` | Log level |

## Protocol

JSON-RPC 2.0 over stdio (standard MCP).

### Initialize

```json
{"jsonrpc":"2.0","id":1,"method":"initialize","params":{}}
```

### Tools List

```json
{"jsonrpc":"2.0","id":2,"method":"tools/list","params":{}}
```

### Tool Call

```json
{
  "jsonrpc": "2.0",
  "id": 3,
  "method": "tools/call",
  "params": {
    "name": "memory_store",
    "arguments": {
      "content": "We decided to use PostgreSQL",
      "kind": "decision"
    }
  }
}
```

## OpenClaw Integration

Add to OpenClaw config:

```yaml
mcp:
  servers:
    gam:
      command: python3
      args: ["/path/to/gam_mcp_server.py"]
      env:
        GAM_API_KEY: "your-api-key"
        GAM_API_URL: "https://gam-service-production.up.railway.app"
```

## Telemetry

All operations emit structured JSON logs to stderr:

```json
{
  "timestamp": "2026-03-20T19:56:09Z",
  "level": "INFO",
  "service": "gam-mcp",
  "version": "1.0.0",
  "event_type": "gam.api.store.succeeded",
  "correlation_id": "mcp-ba29a02d950b",
  "memory_id": 10636,
  "duration_ms": 586
}
```

Event types:
- `mcp.request.received`
- `mcp.request.completed`
- `mcp.tool.called`
- `gam.api.store.started`
- `gam.api.store.succeeded`
- `gam.api.store.failed`
- `gam.api.search.started`
- `gam.api.search.succeeded`
- `gam.api.search.failed`
