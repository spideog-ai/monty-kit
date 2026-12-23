import asyncio
import base64
import json
from contextlib import AsyncExitStack
from dataclasses import dataclass, field
from typing import Any

import httpx2
from mcp.client.session import ClientSession
from mcp.client.streamable_http import streamable_http_client
from mcp.types import ImageContent, TextContent

from monty.core.config import load_config
from monty.core.tokens import load_token
from monty.nodes import fleet_url

CONFIG_PATH = "/etc/monty/monty.toml"
FLEET_CREDENTIAL = "monty-fleet-token"
CALL_DEADLINE_SECONDS = 20.0


@dataclass
class ToolOutcome:
    is_error: bool
    text: list[str] = field(default_factory=list[str])
    images: list[bytes] = field(default_factory=list[bytes])
    structured: dict[str, Any] | None = None

    @property
    def summary(self) -> str:
        return " ".join(self.text) or ("image" if self.images else "no output")


async def call_tool_async(
    name: str, arguments: dict[str, Any], config_path: str = CONFIG_PATH
) -> ToolOutcome:
    fleet = load_config(config_path).fleet
    token = load_token(fleet.mcp_token_file, credential=FLEET_CREDENTIAL)
    url = fleet_url(fleet.mcp_host, fleet.mcp_port)
    async with AsyncExitStack() as stack:
        client = await stack.enter_async_context(
            httpx2.AsyncClient(headers={"Authorization": f"Bearer {token}"})
        )
        read, write = await stack.enter_async_context(
            streamable_http_client(url, http_client=client)
        )
        session = await stack.enter_async_context(ClientSession(read, write))
        await session.initialize()
        result = await session.call_tool(name, arguments)
    outcome = ToolOutcome(is_error=bool(result.is_error))
    for block in result.content:
        if isinstance(block, TextContent):
            outcome.text.append(block.text)
        elif isinstance(block, ImageContent):
            outcome.images.append(base64.b64decode(block.data))
    outcome.structured = result.structured_content
    return outcome


def call_tool(name: str, arguments: dict[str, Any] | None = None) -> ToolOutcome:
    async def run() -> ToolOutcome:
        return await asyncio.wait_for(
            call_tool_async(name, arguments or {}), CALL_DEADLINE_SECONDS
        )

    try:
        return asyncio.run(run())
    except Exception as error:
        return ToolOutcome(
            is_error=True, text=[f"fleet call failed: {type(error).__name__}"]
        )


def fleet_workers() -> list[dict[str, Any]] | None:
    outcome = call_tool("fleet_status")
    if outcome.is_error or outcome.structured is None:
        return None
    return list(outcome.structured["workers"])


def main(argv: list[str]) -> int:
    arguments = json.loads(argv[1]) if len(argv) > 1 else {}
    outcome = call_tool(argv[0], arguments)
    print(
        json.dumps(
            {
                "is_error": outcome.is_error,
                "text": outcome.text,
                "structured": outcome.structured,
                "images": [
                    base64.b64encode(image).decode() for image in outcome.images
                ],
            }
        )
    )
    return 0
