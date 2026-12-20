import argparse
import json
from pathlib import Path

from app.mcp_app import create_app
from app.mcp_server import tool_definitions


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Export or verify REST and MCP schemas"
    )
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[2] / "contracts"
    app = create_app()
    definitions = tool_definitions(app.state.mcp_contracts)
    files = {
        root / "openapi.json": app.openapi(),
        root / "mcp" / "tools.json": {
            "endpoint": "/mcp",
            "transport": "streamable-http",
            "authentication": "bearer",
            "tools": [
                tool.model_dump(mode="json", exclude_none=True) for tool in definitions
            ],
        },
    }
    for path, payload in files.items():
        content = (
            json.dumps(payload, indent=2, ensure_ascii=False, sort_keys=True) + "\n"
        )
        if args.check:
            if not path.exists() or path.read_text(encoding="utf-8") != content:
                parser.exit(1, f"Contract drift: {path.name}\n")
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
