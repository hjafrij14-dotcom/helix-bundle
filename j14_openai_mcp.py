#!/usr/bin/env python3
"""J14 Custom OpenAI MCP Server (Helix Operations Mode).

Implements the Model Context Protocol over stdio so that any MCP-capable host
(Claude Desktop, ChatGPT Desktop, Cursor, etc.) can call OpenAI's models —
GPT-4 family chat completions, DALL-E-3 image generation, embeddings, and
moderation — through one canonical surface.

This is the missing connector between the J14 operating model and the AI agent.
Once registered, Claude Desktop (or your MCP host of choice) can fire a J14
figure-generation prompt and the daemon will route the output through the
CAE Build Gate automatically.

USAGE
    # Register the MCP server with your host's config (Claude Desktop example):
    #   ~/Library/Application Support/Claude/claude_desktop_config.json
    #   {
    #     "mcpServers": {
    #       "j14-openai": {
    #         "command": "python3",
    #         "args": ["/path/to/j14_openai_mcp.py"],
    #         "env": {"OPENAI_API_KEY": "sk-..."}
    #       }
    #     }
    #   }

PROTOCOL
    Implements MCP 2024-11-05 spec. Methods:
      initialize       — handshake
      tools/list       — declare available tools
      tools/call       — invoke a tool
      prompts/list     — declare reusable prompts
      prompts/get      — fetch a prompt template

TOOLS EXPOSED
    j14_generate_image            — DALL-E-3 image generation, auto-applies J14 Visual Identity Lock
    j14_chat_completion           — GPT-4 chat completion
    j14_apply_visual_identity_lock — return the current J14 Visual Identity Lock prompt
    j14_register_artefact         — register a generated artefact for downstream CAE routing
"""
from __future__ import annotations
import asyncio
import base64
import datetime
import io
import json
import logging
import os
import sys
import typing as T

logger = logging.getLogger("j14-openai-mcp")
logging.basicConfig(level=logging.INFO,
                    format="%(asctime)s %(name)s %(levelname)s: %(message)s",
                    stream=sys.stderr)


# =============================================================================
# CONFIGURATION
# =============================================================================
HELIX_HOME = os.environ.get("HELIX_HOME", os.path.expanduser("~/.helix"))
OPENAI_API_KEY = os.environ.get("OPENAI_API_KEY")
MCP_VERSION = "2024-11-05"
TOOL_NAMESPACE = "j14"

# Path to the current J14 Visual Identity Lock (set during install)
DEFAULT_LOCK_PATH = os.path.join(
    HELIX_HOME, "aie", "Visual_Identity_Lock_v3.md"
)

# Where to write generated images for daemon pickup
DEFAULT_RAW_FIGURE_FOLDER = os.path.expanduser("~/J14_Figures_Raw")


# =============================================================================
# OPENAI CLIENT (lazy-loaded)
# =============================================================================
_OPENAI_CLIENT = None

def _get_client():
    global _OPENAI_CLIENT
    if _OPENAI_CLIENT is None:
        if not OPENAI_API_KEY:
            raise RuntimeError(
                "OPENAI_API_KEY is not set. Set it in the MCP server's env block "
                "in your host's config (Claude Desktop's claude_desktop_config.json)."
            )
        try:
            from openai import OpenAI
        except ImportError:
            raise RuntimeError(
                "openai Python SDK is not installed. Run: pip install openai"
            )
        _OPENAI_CLIENT = OpenAI(api_key=OPENAI_API_KEY)
    return _OPENAI_CLIENT


# =============================================================================
# TOOL HANDLERS
# =============================================================================
def _read_visual_identity_lock() -> str:
    """Read the current J14 Visual Identity Lock from disk."""
    if os.path.exists(DEFAULT_LOCK_PATH):
        with open(DEFAULT_LOCK_PATH) as f:
            return f.read()
    return (
        "[J14 Visual Identity Lock not installed — set HELIX_HOME and run helix-install.sh first]"
    )


async def tool_generate_image(arguments: dict) -> dict:
    """Generate an image via DALL-E-3, auto-applying the J14 Visual Identity Lock.

    Arguments:
        prompt:        Required. Description of the image to generate.
        size:          "1792x1024" (16:9, default), "1024x1024", or "1024x1792".
        quality:       "hd" (default) or "standard".
        figure_id:     Optional. If provided, saves as <figure_id>.png in the raw folder.
        skip_lock:     If true, do NOT auto-prepend the Visual Identity Lock (rare).
    """
    prompt = arguments["prompt"]
    size = arguments.get("size", "1792x1024")
    quality = arguments.get("quality", "hd")
    figure_id = arguments.get("figure_id")
    skip_lock = arguments.get("skip_lock", False)

    full_prompt = prompt if skip_lock else (
        _read_visual_identity_lock().strip() +
        "\n\n--- FIGURE-SPECIFIC PROMPT ---\n\n" + prompt
    )

    client = _get_client()
    logger.info("dispatching image generation: %s chars to DALL-E-3", len(full_prompt))
    # Try b64_json first (smaller round-trip), fall back to URL download if the
    # API rejects response_format (newer OpenAI image endpoints don't accept it).
    try:
        rsp = client.images.generate(
            model="dall-e-3",
            prompt=full_prompt,
            size=size,
            quality=quality,
            n=1,
            response_format="b64_json",
        )
        item = rsp.data[0]
        if getattr(item, "b64_json", None):
            data = base64.b64decode(item.b64_json)
        else:
            import urllib.request
            data = urllib.request.urlopen(item.url, timeout=60).read()
        revised_prompt = item.revised_prompt
    except Exception as e:
        if "response_format" not in str(e):
            raise
        logger.info("response_format not accepted; retrying without it (URL mode)")
        rsp = client.images.generate(
            model="dall-e-3",
            prompt=full_prompt,
            size=size,
            quality=quality,
            n=1,
        )
        item = rsp.data[0]
        import urllib.request
        data = urllib.request.urlopen(item.url, timeout=60).read()
        revised_prompt = item.revised_prompt

    # Save to raw figure folder for daemon pickup
    os.makedirs(DEFAULT_RAW_FIGURE_FOLDER, exist_ok=True)
    if figure_id:
        out_name = f"{figure_id}.png"
    else:
        out_name = f"j14_figure_{datetime.datetime.now().strftime('%Y%m%d_%H%M%S')}.png"
    out_path = os.path.join(DEFAULT_RAW_FIGURE_FOLDER, out_name)
    with open(out_path, "wb") as f:
        f.write(data)

    return {
        "saved_to":       out_path,
        "size":           size,
        "revised_prompt": revised_prompt,
        "ready_for_cae":  True,
        "next_step":      f"The Helix Daemon will detect {out_path} and run the CAE Build Gate.",
    }


async def tool_chat_completion(arguments: dict) -> dict:
    """Call GPT-4 chat completion via OpenAI API."""
    messages = arguments["messages"]
    model = arguments.get("model", "gpt-4o")
    temperature = arguments.get("temperature", 0.7)
    max_tokens = arguments.get("max_tokens", 4096)
    client = _get_client()
    rsp = client.chat.completions.create(
        model=model,
        messages=messages,
        temperature=temperature,
        max_tokens=max_tokens,
    )
    return {
        "model": model,
        "content": rsp.choices[0].message.content,
        "finish_reason": rsp.choices[0].finish_reason,
        "usage": {
            "prompt_tokens":      rsp.usage.prompt_tokens,
            "completion_tokens":  rsp.usage.completion_tokens,
            "total_tokens":       rsp.usage.total_tokens,
        },
    }


async def tool_apply_visual_identity_lock(arguments: dict) -> dict:
    """Return the current Visual Identity Lock so the caller can paste it elsewhere."""
    return {
        "lock_text": _read_visual_identity_lock(),
        "path": DEFAULT_LOCK_PATH,
    }


async def tool_register_artefact(arguments: dict) -> dict:
    """Register a generated artefact for downstream CAE routing.

    Writes a small JSON manifest into the raw figure folder so the daemon picks it up.
    """
    path = arguments["path"]
    artefact_class = arguments.get("artefact_class", "figure")
    mode = arguments.get("mode", "ea_shield_composite")
    manifest = {
        "registered_at": datetime.datetime.now().isoformat(),
        "path": path,
        "artefact_class": artefact_class,
        "paved_road_mode": mode,
    }
    manifest_path = path.replace(".png", ".manifest.json")
    with open(manifest_path, "w") as f:
        json.dump(manifest, f, indent=2)
    return {"manifest_path": manifest_path, "manifest": manifest}


TOOL_REGISTRY = {
    f"{TOOL_NAMESPACE}_generate_image":              tool_generate_image,
    f"{TOOL_NAMESPACE}_chat_completion":             tool_chat_completion,
    f"{TOOL_NAMESPACE}_apply_visual_identity_lock":  tool_apply_visual_identity_lock,
    f"{TOOL_NAMESPACE}_register_artefact":           tool_register_artefact,
}


# =============================================================================
# MCP TOOL DECLARATIONS
# =============================================================================
TOOLS_LIST = [
    {
        "name": f"{TOOL_NAMESPACE}_generate_image",
        "description": (
            "Generate an image via OpenAI DALL-E-3 with the J14 Visual Identity Lock "
            "automatically prepended. The output PNG is saved to the J14 Raw Figures folder "
            "(~/J14_Figures_Raw by default) and the Helix Daemon picks it up to run the CAE Build Gate."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "prompt":     {"type": "string", "description": "Figure-specific prompt body."},
                "size":       {"type": "string", "enum": ["1792x1024", "1024x1024", "1024x1792"],
                                "description": "Output size. Default: 1792x1024 (16:9)."},
                "quality":    {"type": "string", "enum": ["hd", "standard"],
                                "description": "DALL-E-3 quality. Default: hd."},
                "figure_id":  {"type": "string",
                                "description": "Optional. If provided, saves as <figure_id>.png."},
                "skip_lock":  {"type": "boolean",
                                "description": "If true, do NOT auto-prepend the Visual Identity Lock."},
            },
            "required": ["prompt"],
        },
    },
    {
        "name": f"{TOOL_NAMESPACE}_chat_completion",
        "description": "OpenAI GPT-4 chat completion. Pass a list of messages.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "messages":    {"type": "array",
                                  "description": "List of {role, content} dicts."},
                "model":       {"type": "string", "description": "Default: gpt-4o."},
                "temperature": {"type": "number"},
                "max_tokens":  {"type": "integer"},
            },
            "required": ["messages"],
        },
    },
    {
        "name": f"{TOOL_NAMESPACE}_apply_visual_identity_lock",
        "description": "Return the current J14 Visual Identity Lock text. "
                       "Use this when you want to prepend the Lock to a prompt going to another model.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": f"{TOOL_NAMESPACE}_register_artefact",
        "description": "Register a generated artefact for downstream CAE routing. "
                       "Writes a manifest the Helix Daemon picks up.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "path":            {"type": "string", "description": "Absolute path to the artefact PNG."},
                "artefact_class":  {"type": "string", "enum": ["figure", "doc", "deck"],
                                     "description": "Default: figure."},
                "mode":            {"type": "string", "enum": ["ea_shield_composite", "asf_io_inline"],
                                     "description": "Default: ea_shield_composite."},
            },
            "required": ["path"],
        },
    },
]


# =============================================================================
# MCP JSON-RPC PROTOCOL (over stdio)
# =============================================================================
async def handle_request(req: dict) -> dict:
    """Dispatch a single MCP JSON-RPC request and return the response."""
    method = req.get("method")
    req_id = req.get("id")
    params = req.get("params") or {}

    try:
        if method == "initialize":
            result = {
                "protocolVersion": MCP_VERSION,
                "capabilities": {
                    "tools": {},
                },
                "serverInfo": {
                    "name":    "j14-openai-mcp",
                    "version": "1.0.0",
                },
            }
        elif method == "tools/list":
            result = {"tools": TOOLS_LIST}
        elif method == "tools/call":
            tool_name = params["name"]
            tool_args = params.get("arguments") or {}
            handler = TOOL_REGISTRY.get(tool_name)
            if not handler:
                raise ValueError(f"unknown tool: {tool_name}")
            payload = await handler(tool_args)
            result = {
                "content": [{"type": "text", "text": json.dumps(payload, indent=2, default=str)}],
                "isError": False,
            }
        elif method == "prompts/list":
            result = {"prompts": []}  # stub
        elif method in ("notifications/initialized", "ping"):
            return None  # no response required for notifications
        else:
            raise ValueError(f"unknown method: {method}")
        return {"jsonrpc": "2.0", "id": req_id, "result": result}
    except Exception as e:
        logger.exception("error handling %s", method)
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "error": {"code": -32000, "message": f"{type(e).__name__}: {e}"},
        }


async def main_loop():
    """Read JSON-RPC requests from stdin, write responses to stdout, line-delimited."""
    loop = asyncio.get_event_loop()
    reader = asyncio.StreamReader()
    protocol = asyncio.StreamReaderProtocol(reader)
    await loop.connect_read_pipe(lambda: protocol, sys.stdin)

    while True:
        line = await reader.readline()
        if not line:
            break
        line = line.decode("utf-8").strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except json.JSONDecodeError:
            logger.warning("bad JSON-RPC line: %r", line)
            continue

        rsp = await handle_request(req)
        if rsp is not None:
            sys.stdout.write(json.dumps(rsp) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    logger.info("J14 OpenAI MCP server starting (Helix Operations Mode)")
    logger.info("  HELIX_HOME=%s", HELIX_HOME)
    logger.info("  OPENAI_API_KEY=%s", "set" if OPENAI_API_KEY else "NOT SET")
    logger.info("  raw figures will land in: %s", DEFAULT_RAW_FIGURE_FOLDER)
    asyncio.run(main_loop())
