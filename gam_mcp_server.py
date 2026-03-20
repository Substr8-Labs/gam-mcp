#!/usr/bin/env python3
"""
GAM MCP Server v1.1

A Model Context Protocol server that exposes GAM memory operations as tools.
Designed to be used with OpenClaw, Claude, and other MCP-compatible agents.

Tools (v1.1 - complete):
- memory_store: Store a memory with auto-salience scoring
- memory_search: Hybrid search with attention ranking
- memory_context: Assemble context pack for a task
- memory_pin: Promote memory to permanently important
- memory_get_related: Find semantically related memories

Protocol: JSON-RPC 2.0 over stdio
"""

import os
import sys
import json
import uuid
import time
import logging
import traceback
from datetime import datetime, timezone
from typing import Optional, Dict, Any, List

import requests

# ============================================================
# Configuration
# ============================================================

GAM_API_URL = os.getenv("GAM_API_URL", "https://gam-service-production.up.railway.app")
GAM_API_KEY = os.getenv("GAM_API_KEY", "")
LOG_LEVEL = os.getenv("GAM_MCP_LOG_LEVEL", "INFO")
SERVICE_NAME = "gam-mcp"
SERVICE_VERSION = "1.1.0"

# ============================================================
# Structured Logging
# ============================================================

class StructuredLogger:
    """JSON structured logger for telemetry."""
    
    def __init__(self, name: str):
        self.name = name
        self.logger = logging.getLogger(name)
        handler = logging.StreamHandler(sys.stderr)
        handler.setFormatter(logging.Formatter('%(message)s'))
        self.logger.addHandler(handler)
        self.logger.setLevel(getattr(logging, LOG_LEVEL))
    
    def _emit(self, level: str, event_type: str, **kwargs):
        """Emit structured log event."""
        event = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "level": level,
            "service": SERVICE_NAME,
            "version": SERVICE_VERSION,
            "event_type": event_type,
            **kwargs
        }
        self.logger.log(getattr(logging, level), json.dumps(event))
    
    def info(self, event_type: str, **kwargs):
        self._emit("INFO", event_type, **kwargs)
    
    def error(self, event_type: str, **kwargs):
        self._emit("ERROR", event_type, **kwargs)
    
    def debug(self, event_type: str, **kwargs):
        self._emit("DEBUG", event_type, **kwargs)

log = StructuredLogger(SERVICE_NAME)

# ============================================================
# Correlation ID
# ============================================================

def generate_correlation_id() -> str:
    """Generate unique correlation ID for request tracing."""
    return f"mcp-{uuid.uuid4().hex[:12]}"

# ============================================================
# GAM API Client
# ============================================================

class GAMClient:
    """Client for GAM API with structured telemetry."""
    
    def __init__(self, base_url: str, api_key: str):
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.session = requests.Session()
        self.session.headers.update({
            "Content-Type": "application/json",
            "X-API-Key": api_key
        })
    
    def store(self, content: str, kind: str = "note", 
              source: str = "mcp", session_id: str = None,
              tags: List[str] = None, correlation_id: str = None) -> Dict:
        """Store a memory via GAM API."""
        start_time = time.time()
        correlation_id = correlation_id or generate_correlation_id()
        
        payload = {
            "content": content,
            "memory_kind": kind,
            "source_channel": source,
            "metadata": {}
        }
        if session_id:
            payload["session_id"] = session_id
        if tags:
            payload["metadata"]["tags"] = tags
        
        log.info("gam.api.store.started", 
                 correlation_id=correlation_id,
                 content_length=len(content),
                 memory_kind=kind)
        
        try:
            response = self.session.post(
                f"{self.base_url}/memory",
                json=payload,
                timeout=30
            )
            duration_ms = int((time.time() - start_time) * 1000)
            
            if response.status_code == 200:
                result = response.json()
                log.info("gam.api.store.succeeded",
                         correlation_id=correlation_id,
                         memory_id=result.get("id"),
                         status=result.get("status"),
                         salience_score=result.get("salience_score"),
                         duration_ms=duration_ms)
                return result
            else:
                log.error("gam.api.store.failed",
                          correlation_id=correlation_id,
                          status_code=response.status_code,
                          error=response.text[:500],
                          duration_ms=duration_ms)
                return {"error": f"API error: {response.status_code}", "detail": response.text}
        
        except Exception as e:
            duration_ms = int((time.time() - start_time) * 1000)
            log.error("gam.api.store.exception",
                      correlation_id=correlation_id,
                      error=str(e),
                      duration_ms=duration_ms)
            return {"error": str(e)}
    
    def search(self, query: str, limit: int = 5, kind: str = None,
               min_score: float = 0.3, correlation_id: str = None) -> Dict:
        """Search memories via GAM API."""
        start_time = time.time()
        correlation_id = correlation_id or generate_correlation_id()
        
        payload = {
            "query": query,
            "limit": limit,
            "min_similarity": min_score
        }
        
        log.info("gam.api.search.started",
                 correlation_id=correlation_id,
                 query_length=len(query),
                 limit=limit)
        
        try:
            response = self.session.post(
                f"{self.base_url}/search",
                json=payload,
                timeout=30
            )
            duration_ms = int((time.time() - start_time) * 1000)
            
            if response.status_code == 200:
                results = response.json()
                
                # Filter by kind if specified
                if kind and kind != "all":
                    results = [r for r in results if r.get("memory_kind") == kind]
                
                log.info("gam.api.search.succeeded",
                         correlation_id=correlation_id,
                         result_count=len(results),
                         duration_ms=duration_ms)
                
                return {"results": results, "total": len(results)}
            else:
                log.error("gam.api.search.failed",
                          correlation_id=correlation_id,
                          status_code=response.status_code,
                          error=response.text[:500],
                          duration_ms=duration_ms)
                return {"error": f"API error: {response.status_code}", "results": []}
        
        except Exception as e:
            duration_ms = int((time.time() - start_time) * 1000)
            log.error("gam.api.search.exception",
                      correlation_id=correlation_id,
                      error=str(e),
                      duration_ms=duration_ms)
            return {"error": str(e), "results": []}
    
    def build_context(self, task: str, max_tokens: int = 2000,
                      include_decisions: bool = True,
                      include_milestones: bool = True,
                      correlation_id: str = None) -> Dict:
        """Build a context pack for a task."""
        start_time = time.time()
        correlation_id = correlation_id or generate_correlation_id()
        
        payload = {
            "task": task,
            "max_tokens": max_tokens,
            "include_decisions": include_decisions,
            "include_milestones": include_milestones
        }
        
        log.info("gam.api.context.started",
                 correlation_id=correlation_id,
                 task_length=len(task),
                 max_tokens=max_tokens)
        
        try:
            response = self.session.post(
                f"{self.base_url}/context",
                json=payload,
                timeout=30
            )
            duration_ms = int((time.time() - start_time) * 1000)
            
            if response.status_code == 200:
                result = response.json()
                log.info("gam.api.context.succeeded",
                         correlation_id=correlation_id,
                         memory_count=len(result.get("memory_ids", [])),
                         token_count=result.get("token_count"),
                         duration_ms=duration_ms)
                return result
            else:
                log.error("gam.api.context.failed",
                          correlation_id=correlation_id,
                          status_code=response.status_code,
                          error=response.text[:500],
                          duration_ms=duration_ms)
                return {"error": f"API error: {response.status_code}"}
        
        except Exception as e:
            duration_ms = int((time.time() - start_time) * 1000)
            log.error("gam.api.context.exception",
                      correlation_id=correlation_id,
                      error=str(e),
                      duration_ms=duration_ms)
            return {"error": str(e)}
    
    def pin(self, memory_id: int, correlation_id: str = None) -> Dict:
        """Pin a memory (set salience to 1.0)."""
        start_time = time.time()
        correlation_id = correlation_id or generate_correlation_id()
        
        log.info("gam.api.pin.started",
                 correlation_id=correlation_id,
                 memory_id=memory_id)
        
        try:
            response = self.session.post(
                f"{self.base_url}/memory/{memory_id}/pin",
                timeout=30
            )
            duration_ms = int((time.time() - start_time) * 1000)
            
            if response.status_code == 200:
                result = response.json()
                log.info("gam.api.pin.succeeded",
                         correlation_id=correlation_id,
                         memory_id=memory_id,
                         previous_salience=result.get("previous_salience"),
                         duration_ms=duration_ms)
                return result
            else:
                log.error("gam.api.pin.failed",
                          correlation_id=correlation_id,
                          status_code=response.status_code,
                          error=response.text[:500],
                          duration_ms=duration_ms)
                return {"error": f"API error: {response.status_code}"}
        
        except Exception as e:
            duration_ms = int((time.time() - start_time) * 1000)
            log.error("gam.api.pin.exception",
                      correlation_id=correlation_id,
                      error=str(e),
                      duration_ms=duration_ms)
            return {"error": str(e)}
    
    def get_related(self, memory_id: int, limit: int = 5,
                    correlation_id: str = None) -> Dict:
        """Get memories related to a given memory."""
        start_time = time.time()
        correlation_id = correlation_id or generate_correlation_id()
        
        log.info("gam.api.related.started",
                 correlation_id=correlation_id,
                 memory_id=memory_id,
                 limit=limit)
        
        try:
            response = self.session.get(
                f"{self.base_url}/memory/{memory_id}/related",
                params={"limit": limit},
                timeout=30
            )
            duration_ms = int((time.time() - start_time) * 1000)
            
            if response.status_code == 200:
                result = response.json()
                log.info("gam.api.related.succeeded",
                         correlation_id=correlation_id,
                         memory_id=memory_id,
                         related_count=len(result.get("related", [])),
                         duration_ms=duration_ms)
                return result
            else:
                log.error("gam.api.related.failed",
                          correlation_id=correlation_id,
                          status_code=response.status_code,
                          error=response.text[:500],
                          duration_ms=duration_ms)
                return {"error": f"API error: {response.status_code}"}
        
        except Exception as e:
            duration_ms = int((time.time() - start_time) * 1000)
            log.error("gam.api.related.exception",
                      correlation_id=correlation_id,
                      error=str(e),
                      duration_ms=duration_ms)
            return {"error": str(e)}

# ============================================================
# MCP Tool Definitions (All 5)
# ============================================================

TOOLS = [
    {
        "name": "memory_store",
        "description": "Store a memory in GAM with automatic importance scoring. Use this to remember decisions, milestones, tasks, and important context.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "content": {
                    "type": "string",
                    "description": "The memory content to store"
                },
                "kind": {
                    "type": "string",
                    "enum": ["note", "decision", "milestone", "task", "chat"],
                    "default": "note",
                    "description": "Type of memory (affects importance scoring)"
                },
                "source": {
                    "type": "string",
                    "default": "agent",
                    "description": "Source of the memory (agent name, tool, etc)"
                },
                "session_id": {
                    "type": "string",
                    "description": "Optional session context"
                },
                "tags": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Optional tags for categorization"
                }
            },
            "required": ["content"]
        }
    },
    {
        "name": "memory_search",
        "description": "Search memories using semantic similarity and importance ranking. Results are ranked by a hybrid score combining relevance and salience.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "Search query"
                },
                "limit": {
                    "type": "integer",
                    "default": 5,
                    "description": "Maximum results to return"
                },
                "kind": {
                    "type": "string",
                    "enum": ["note", "decision", "milestone", "task", "chat", "all"],
                    "default": "all",
                    "description": "Filter by memory kind"
                },
                "min_score": {
                    "type": "number",
                    "default": 0.3,
                    "description": "Minimum score threshold"
                }
            },
            "required": ["query"]
        }
    },
    {
        "name": "memory_context",
        "description": "Assemble a context pack for a task from relevant memories. Returns formatted context ready for prompt injection, prioritizing decisions and milestones.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "task": {
                    "type": "string",
                    "description": "Description of the current task"
                },
                "max_tokens": {
                    "type": "integer",
                    "default": 2000,
                    "description": "Maximum tokens for context pack"
                },
                "include_decisions": {
                    "type": "boolean",
                    "default": True,
                    "description": "Include relevant decisions"
                },
                "include_milestones": {
                    "type": "boolean",
                    "default": True,
                    "description": "Include relevant milestones"
                }
            },
            "required": ["task"]
        }
    },
    {
        "name": "memory_pin",
        "description": "Pin a memory as permanently important. This sets the salience score to 1.0 and marks it as operator-validated.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "memory_id": {
                    "type": "integer",
                    "description": "ID of the memory to pin"
                }
            },
            "required": ["memory_id"]
        }
    },
    {
        "name": "memory_get_related",
        "description": "Find memories related to a given memory using semantic similarity.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "memory_id": {
                    "type": "integer",
                    "description": "ID of the memory to find relations for"
                },
                "limit": {
                    "type": "integer",
                    "default": 5,
                    "description": "Maximum related memories to return"
                }
            },
            "required": ["memory_id"]
        }
    }
]

# ============================================================
# MCP Protocol Handler
# ============================================================

class MCPServer:
    """MCP JSON-RPC server over stdio."""
    
    def __init__(self):
        self.client = GAMClient(GAM_API_URL, GAM_API_KEY)
        self.tools = {t["name"]: t for t in TOOLS}
    
    def handle_request(self, request: Dict) -> Dict:
        """Handle a JSON-RPC request."""
        method = request.get("method", "")
        params = request.get("params", {})
        request_id = request.get("id")
        correlation_id = generate_correlation_id()
        
        log.info("mcp.request.received",
                 correlation_id=correlation_id,
                 method=method,
                 request_id=request_id)
        
        start_time = time.time()
        
        try:
            if method == "initialize":
                result = self._handle_initialize(params)
            elif method == "tools/list":
                result = self._handle_tools_list(params)
            elif method == "tools/call":
                result = self._handle_tools_call(params, correlation_id)
            elif method == "ping":
                result = {"pong": True}
            else:
                result = {"error": f"Unknown method: {method}"}
            
            duration_ms = int((time.time() - start_time) * 1000)
            log.info("mcp.request.completed",
                     correlation_id=correlation_id,
                     method=method,
                     duration_ms=duration_ms,
                     success="error" not in result)
            
            return {
                "jsonrpc": "2.0",
                "id": request_id,
                "result": result
            }
        
        except Exception as e:
            duration_ms = int((time.time() - start_time) * 1000)
            log.error("mcp.request.failed",
                      correlation_id=correlation_id,
                      method=method,
                      error=str(e),
                      traceback=traceback.format_exc(),
                      duration_ms=duration_ms)
            
            return {
                "jsonrpc": "2.0",
                "id": request_id,
                "error": {
                    "code": -32000,
                    "message": str(e)
                }
            }
    
    def _handle_initialize(self, params: Dict) -> Dict:
        """Handle MCP initialize request."""
        return {
            "protocolVersion": "2024-11-05",
            "capabilities": {
                "tools": {}
            },
            "serverInfo": {
                "name": "gam-mcp",
                "version": SERVICE_VERSION
            }
        }
    
    def _handle_tools_list(self, params: Dict) -> Dict:
        """Handle tools/list request."""
        return {"tools": TOOLS}
    
    def _handle_tools_call(self, params: Dict, correlation_id: str) -> Dict:
        """Handle tools/call request."""
        tool_name = params.get("name", "")
        arguments = params.get("arguments", {})
        
        log.info("mcp.tool.called",
                 correlation_id=correlation_id,
                 tool_name=tool_name,
                 arguments_keys=list(arguments.keys()))
        
        if tool_name == "memory_store":
            return self._tool_memory_store(arguments, correlation_id)
        elif tool_name == "memory_search":
            return self._tool_memory_search(arguments, correlation_id)
        elif tool_name == "memory_context":
            return self._tool_memory_context(arguments, correlation_id)
        elif tool_name == "memory_pin":
            return self._tool_memory_pin(arguments, correlation_id)
        elif tool_name == "memory_get_related":
            return self._tool_memory_get_related(arguments, correlation_id)
        else:
            return {
                "content": [{
                    "type": "text",
                    "text": f"Unknown tool: {tool_name}"
                }],
                "isError": True
            }
    
    def _tool_memory_store(self, args: Dict, correlation_id: str) -> Dict:
        """Execute memory_store tool."""
        content = args.get("content", "")
        kind = args.get("kind", "note")
        source = args.get("source", "agent")
        session_id = args.get("session_id")
        tags = args.get("tags", [])
        
        result = self.client.store(
            content=content,
            kind=kind,
            source=source,
            session_id=session_id,
            tags=tags,
            correlation_id=correlation_id
        )
        
        if "error" in result:
            return {
                "content": [{
                    "type": "text",
                    "text": f"Failed to store memory: {result['error']}"
                }],
                "isError": True
            }
        
        return {
            "content": [{
                "type": "text",
                "text": json.dumps({
                    "memory_id": result.get("id"),
                    "status": result.get("status"),
                    "salience_score": result.get("salience_score")
                }, indent=2)
            }]
        }
    
    def _tool_memory_search(self, args: Dict, correlation_id: str) -> Dict:
        """Execute memory_search tool."""
        query = args.get("query", "")
        limit = args.get("limit", 5)
        kind = args.get("kind", "all")
        min_score = args.get("min_score", 0.3)
        
        result = self.client.search(
            query=query,
            limit=limit,
            kind=kind,
            min_score=min_score,
            correlation_id=correlation_id
        )
        
        if "error" in result and not result.get("results"):
            return {
                "content": [{
                    "type": "text",
                    "text": f"Search failed: {result['error']}"
                }],
                "isError": True
            }
        
        results = result.get("results", [])
        if not results:
            return {
                "content": [{
                    "type": "text",
                    "text": "No memories found matching the query."
                }]
            }
        
        formatted = []
        for r in results:
            formatted.append({
                "id": r.get("id"),
                "content": r.get("content"),
                "kind": r.get("memory_kind"),
                "score": r.get("final_score"),
                "similarity": r.get("similarity"),
                "salience": r.get("salience_score")
            })
        
        return {
            "content": [{
                "type": "text",
                "text": json.dumps({
                    "query": query,
                    "total": len(formatted),
                    "results": formatted
                }, indent=2)
            }]
        }
    
    def _tool_memory_context(self, args: Dict, correlation_id: str) -> Dict:
        """Execute memory_context tool."""
        task = args.get("task", "")
        max_tokens = args.get("max_tokens", 2000)
        include_decisions = args.get("include_decisions", True)
        include_milestones = args.get("include_milestones", True)
        
        result = self.client.build_context(
            task=task,
            max_tokens=max_tokens,
            include_decisions=include_decisions,
            include_milestones=include_milestones,
            correlation_id=correlation_id
        )
        
        if "error" in result:
            return {
                "content": [{
                    "type": "text",
                    "text": f"Failed to build context: {result['error']}"
                }],
                "isError": True
            }
        
        return {
            "content": [{
                "type": "text",
                "text": json.dumps({
                    "task": task,
                    "context": result.get("context"),
                    "memory_ids": result.get("memory_ids"),
                    "token_count": result.get("token_count")
                }, indent=2)
            }]
        }
    
    def _tool_memory_pin(self, args: Dict, correlation_id: str) -> Dict:
        """Execute memory_pin tool."""
        memory_id = args.get("memory_id")
        
        if not memory_id:
            return {
                "content": [{
                    "type": "text",
                    "text": "memory_id is required"
                }],
                "isError": True
            }
        
        result = self.client.pin(
            memory_id=memory_id,
            correlation_id=correlation_id
        )
        
        if "error" in result:
            return {
                "content": [{
                    "type": "text",
                    "text": f"Failed to pin memory: {result['error']}"
                }],
                "isError": True
            }
        
        return {
            "content": [{
                "type": "text",
                "text": json.dumps({
                    "memory_id": result.get("memory_id"),
                    "status": result.get("status"),
                    "previous_salience": result.get("previous_salience"),
                    "new_salience": result.get("new_salience")
                }, indent=2)
            }]
        }
    
    def _tool_memory_get_related(self, args: Dict, correlation_id: str) -> Dict:
        """Execute memory_get_related tool."""
        memory_id = args.get("memory_id")
        limit = args.get("limit", 5)
        
        if not memory_id:
            return {
                "content": [{
                    "type": "text",
                    "text": "memory_id is required"
                }],
                "isError": True
            }
        
        result = self.client.get_related(
            memory_id=memory_id,
            limit=limit,
            correlation_id=correlation_id
        )
        
        if "error" in result:
            return {
                "content": [{
                    "type": "text",
                    "text": f"Failed to get related memories: {result['error']}"
                }],
                "isError": True
            }
        
        return {
            "content": [{
                "type": "text",
                "text": json.dumps({
                    "source_memory": result.get("source_memory"),
                    "related": result.get("related")
                }, indent=2)
            }]
        }
    
    def run(self):
        """Run the MCP server (stdio mode)."""
        log.info("mcp.server.started",
                 gam_url=GAM_API_URL,
                 has_api_key=bool(GAM_API_KEY),
                 tool_count=len(TOOLS))
        
        while True:
            try:
                line = sys.stdin.readline()
                if not line:
                    break
                
                request = json.loads(line.strip())
                response = self.handle_request(request)
                
                sys.stdout.write(json.dumps(response) + "\n")
                sys.stdout.flush()
            
            except json.JSONDecodeError as e:
                log.error("mcp.parse.error", error=str(e))
            except KeyboardInterrupt:
                break
            except Exception as e:
                log.error("mcp.server.error", error=str(e))
        
        log.info("mcp.server.stopped")

# ============================================================
# HTTP Mode (for testing)
# ============================================================

def run_http_mode(port: int = 8092):
    """Run as HTTP server for testing."""
    from http.server import HTTPServer, BaseHTTPRequestHandler
    
    server_instance = MCPServer()
    
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            content_length = int(self.headers.get('Content-Length', 0))
            body = self.rfile.read(content_length)
            
            try:
                request = json.loads(body)
                response = server_instance.handle_request(request)
                
                self.send_response(200)
                self.send_header('Content-Type', 'application/json')
                self.end_headers()
                self.wfile.write(json.dumps(response).encode())
            except Exception as e:
                self.send_response(500)
                self.end_headers()
                self.wfile.write(str(e).encode())
        
        def log_message(self, format, *args):
            pass  # Suppress HTTP logs
    
    httpd = HTTPServer(('0.0.0.0', port), Handler)
    log.info("mcp.http.started", port=port, tool_count=len(TOOLS))
    httpd.serve_forever()

# ============================================================
# Main
# ============================================================

if __name__ == "__main__":
    import argparse
    
    parser = argparse.ArgumentParser(description="GAM MCP Server")
    parser.add_argument("--http", action="store_true", help="Run in HTTP mode (for testing)")
    parser.add_argument("--port", type=int, default=8092, help="HTTP port (default: 8092)")
    args = parser.parse_args()
    
    if args.http:
        run_http_mode(args.port)
    else:
        server = MCPServer()
        server.run()
