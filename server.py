import os
import hmac
import logging
from datetime import datetime, timezone
import httpx
from mcp.server import MCPServer
from mcp.server.transport_security import TransportSecuritySettings

APP_NAME = "adil-business-os"
HOST = "0.0.0.0"
PORT = 8080

MCP_API_TOKEN = os.environ.get("MCP_API_TOKEN", "")
DEEPSEEK_API_KEY = os.environ.get("DEEPSEEK_API_KEY", "")

if not MCP_API_TOKEN:
    raise RuntimeError("MCP_API_TOKEN environment variable is required.")
# NOTE (Jarvis edit, 6 Dec 2026): DEEPSEEK_API_KEY is optional at startup so the
# server can run with the ping tool alone. deepseek_chat fails cleanly at call
# time if the key is not set. Adil chose the free DeepSeek chat (no API key).

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(APP_NAME)

mcp = MCPServer(APP_NAME)


@mcp.tool()
async def ping() -> dict:
    """Test the MCP connection and return the current UTC server time."""
    return {
        "ok": True,
        "server_time": datetime.now(timezone.utc).isoformat(),
        "server": APP_NAME,
    }


@mcp.tool()
async def deepseek_chat(message: str) -> str:
    """Send a message to DeepSeek and return its reply text."""
    if not DEEPSEEK_API_KEY:
        raise RuntimeError(
            "DEEPSEEK_API_KEY is not configured on the server. "
            "Add it with: flyctl secrets set DEEPSEEK_API_KEY=<key> --app adil-business-os"
        )
    if not message or not message.strip():
        raise ValueError("Message cannot be empty.")
    url = "https://api.deepseek.com/chat/completions"
    headers = {
        "Authorization": f"Bearer {DEEPSEEK_API_KEY}",
        "Content-Type": "application/json",
    }
    payload = {
        # deepseek-chat was discontinued on 2026-07-24.
        # deepseek-flash with thinking disabled is its current replacement.
        "model": "deepseek-flash",
        "messages": [{"role": "user", "content": message}],
        "thinking": {"type": "disabled"},
        "stream": False,
    }
    try:
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(60.0, connect=10.0)
        ) as client:
            response = await client.post(url, headers=headers, json=payload)
            response.raise_for_status()
            data = response.json()
            return data["choices"][0]["message"]["content"]
    except httpx.HTTPStatusError as exc:
        logger.error("DeepSeek API returned HTTP %s", exc.response.status_code)
        raise RuntimeError(
            f"DeepSeek API request failed: HTTP {exc.response.status_code}"
        ) from None
    except httpx.RequestError:
        logger.exception("DeepSeek API connection failed")
        raise RuntimeError("Unable to connect to the DeepSeek API.") from None
    except (KeyError, IndexError, TypeError):
        logger.exception("Unexpected DeepSeek API response")
        raise RuntimeError("DeepSeek returned an unexpected response.") from None


transport_security = TransportSecuritySettings(
    allowed_hosts=[
        host.strip()
        for host in os.environ.get(
            "ALLOWED_HOSTS",
            "adil-business-os.fly.dev,adil-business-os.fly.dev:*",
        ).split(",")
        if host.strip()
    ],
    allowed_origins=[
        origin.strip()
        for origin in os.environ.get(
            "ALLOWED_ORIGINS",
            "https://adil-business-os.fly.dev",
        ).split(",")
        if origin.strip()
    ],
)


class BearerAuthMiddleware:
    """Require the configured Bearer token on every HTTP request."""

    def __init__(self, app, expected_token: str):
        self.app = app
        self.expected_token = expected_token.encode("utf-8")

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        authorization = dict(
            (key.decode("latin-1"), value.decode("latin-1"))
            for key, value in scope.get("headers", [])
        ).get("authorization", "")
        scheme, separator, supplied_token = authorization.partition(" ")
        valid = (
            separator == " "
            and scheme.lower() == "bearer"
            and hmac.compare_digest(
                supplied_token.encode("utf-8"),
                self.expected_token
            )
        )
        if not valid:
            body = b'{"error":"Unauthorized"}'
            await send({
                "type": "http.response.start",
                "status": 401,
                "headers": [
                    (b"content-type", b"application/json"),
                    (b"www-authenticate", b"Bearer"),
                    (b"content-length", str(len(body)).encode())
                ]
            })
            await send({
                "type": "http.response.body",
                "body": body
            })
            return
        await self.app(scope, receive, send)


# Streamable HTTP Application
mcp_app = mcp.streamable_http_app(
    host=HOST,
    streamable_http_path="/mcp",
    stateless_http=True,
    json_response=True,
    transport_security=transport_security
)

# Every HTTP request must have a valid Bearer token.
app = BearerAuthMiddleware(
    mcp_app,
    MCP_API_TOKEN
)

# Startup
logger.info("%s MCP server initialized", APP_NAME)
logger.info("Transport: Streamable HTTP")
logger.info("Endpoint: /mcp")
logger.info("Authentication: Bearer token enabled")
logger.info("Tools: ping, deepseek_chat")
