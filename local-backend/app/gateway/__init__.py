"""Gateway seams for F6: OpenAI-compatible chat and MCP proxying.

Nothing here is imported by the detection pipeline. Importing the package is cheap and makes no
network call; the route that uses it is `/v1/chat/completions`.
"""
from .mcp_proxy import forward_mcp_request
from .openai_stream import GatewayUnavailable, stream_chat_completion

__all__ = ["GatewayUnavailable", "forward_mcp_request", "stream_chat_completion"]
