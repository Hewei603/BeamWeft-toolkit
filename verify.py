"""Exercise the installed stdio protocol and solver before registering a host."""
import asyncio
import json
import sys

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


EXPECTED_TOOLS = {
    "beamweft_capabilities", "beamweft_catalog", "beamweft_schema", "beamweft_materials",
    "beamweft_run", "beamweft_scan", "beamweft_study", "beamweft_matrix",
    "beamweft_chain", "beamweft_render", "beamweft_example", "beamweft_inspect_package",
}


def check_numerical_pins(entry):
    """Verify the installed distribution versions before trusting a reused environment."""
    from importlib import metadata
    from pathlib import Path

    mismatches = []
    requirements = Path(entry).with_name("requirements.txt")
    for line in requirements.read_text(encoding="utf-8").splitlines():
        name, exact, expected = line.partition("#")[0].partition("==")
        name = name.strip().lower()
        if not exact or name not in {"numpy", "scipy", "mpmath"}:
            continue
        try:
            actual = metadata.version(name)
        except metadata.PackageNotFoundError:
            actual = "missing"
        if actual != expected.strip():
            mismatches.append(f"{name} requires {expected.strip()}, found {actual}")
    if mismatches:
        raise ValueError("Numerical dependency mismatch. " + ". ".join(mismatches)
                         + ". Run this installer again to restore the required versions.")


async def verify(entry, output):
    check_numerical_pins(entry)
    server = StdioServerParameters(command=sys.executable, args=[entry, "mcp"])
    async with asyncio.timeout(60):
        async with stdio_client(server) as streams, ClientSession(*streams) as client:
            await client.initialize()
            available = {tool.name for tool in (await client.list_tools()).tools}
            if not EXPECTED_TOOLS <= available:
                missing = sorted(EXPECTED_TOOLS - available)
                raise ValueError(f"The installed server did not expose the expected scientific tools: {missing}")
            async def read(name, params):
                result = await client.call_tool(name, params)
                if result.isError:
                    raise ValueError(result.content)
                return json.loads(result.content[0].text)
            catalog = await read("beamweft_capabilities", {})
            studies = await read("beamweft_catalog", {})
            if studies.get("total_studies", 0) < 40:
                raise ValueError(f"Expected full deterministic study registry, got {studies.get('total_studies')}")
            if "beamweft_license_status" in available:
                status = await read("beamweft_license_status", {})
                if not status["active"]:
                    return {"status": "connected", "toolkit_version": catalog["version"],
                            "engine_version": catalog["engine_version"],
                            "study_count": studies["total_studies"], "license": status}
            return await read("beamweft_example", {"output": output})


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    print(json.dumps(asyncio.run(verify(*sys.argv[1:])), ensure_ascii=False))
