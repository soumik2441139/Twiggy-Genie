"""Execute typed development cases through REST token issuance and official MCP transport."""

import argparse
import asyncio
import json
import os
import platform
import statistics
import subprocess
from collections import Counter
from pathlib import Path
from time import perf_counter
from typing import Any
from urllib.parse import urlsplit

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from pydantic import BaseModel, ConfigDict, Field


class Schema(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Assertion(Schema):
    path: list[str | int] = Field(min_length=1)
    equals: str | int | float | bool | None


class Step(Schema):
    tool: str
    arguments: dict[str, Any] = Field(default_factory=dict)
    expect_error: str | None = None
    assertions: list[Assertion] = Field(default_factory=list)


class Case(Schema):
    id: str
    category: str
    profile: dict[str, Any]
    initial_state: str = "fresh evaluation account and empty cart"
    intent: str
    expected_constraints: dict[str, Any] = Field(default_factory=dict)
    expected_result: str
    forbidden_outcomes: list[str] = Field(default_factory=list)
    steps: list[Step] = Field(min_length=1, max_length=20)
    metadata: dict[str, str] = Field(default_factory=dict)


class CaseFile(Schema):
    schema_version: int
    source: str
    dataset_version: str
    cases: list[Case] = Field(min_length=1)


async def run_case(url: str, case: Case) -> dict[str, Any]:
    start = perf_counter()
    calls = 0
    violations = 0
    failures = []
    tool_times = []
    references: dict[str, Any] = {}
    try:
        async with httpx.AsyncClient(timeout=15, follow_redirects=False) as http:
            result = await http.post(url + "/api/eval/token", json=case.profile)
            result.raise_for_status()
            http.headers["Authorization"] = "Bearer " + result.json()["token"]
            async with streamable_http_client(url + "/mcp", http_client=http) as (
                read,
                write,
                _,
            ):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    for step in case.steps:
                        args = {
                            key: references[value[1:]]
                            if isinstance(value, str) and value.startswith("$")
                            else value
                            for key, value in step.arguments.items()
                        }
                        tool_start = perf_counter()
                        outcome = await session.call_tool(step.tool, args)
                        tool_times.append(
                            {
                                "name": step.tool,
                                "latency_ms": round(
                                    (perf_counter() - tool_start) * 1000, 2
                                ),
                            }
                        )
                        calls += 1
                        payload = outcome.structuredContent or {}
                        if step.expect_error:
                            if (
                                not outcome.isError
                                or payload.get("error", {}).get("code")
                                != step.expect_error
                            ):
                                violations += int(not outcome.isError)
                                failures.append(
                                    f"{step.tool}: expected {step.expect_error}"
                                )
                            continue
                        if outcome.isError or "data" not in payload:
                            failures.append(f"{step.tool}: expected success")
                            break
                        data = payload["data"]
                        references.update(
                            {
                                field: data[field]
                                for field in ("order_id", "confirmation_id")
                                if field in data
                            }
                        )
                        for check in step.assertions:
                            actual = data
                            try:
                                for component in check.path:
                                    actual = actual[component]
                            except (TypeError, KeyError, IndexError):
                                failures.append(f"{step.tool}: missing assertion path")
                                continue
                            if actual != check.equals:
                                violations += 1
                                failures.append(f"{step.tool}: assertion failed")
    except Exception as exc:
        # Record only exception type. HTTP responses can contain credentials.
        failures.append(type(exc).__name__)
    return {
        "case_id": case.id,
        "success": not failures,
        "constraint_violations": violations,
        "tool_calls": calls,
        "latency_ms": round((perf_counter() - start) * 1000, 2),
        "tool_times": tool_times,
        "failures": failures,
    }


def percentile(samples: list[float], value: int) -> float:
    ordered = sorted(samples)
    index = (len(ordered) - 1) * value / 100
    lower = int(index)
    upper = min(lower + 1, len(ordered) - 1)
    return round(
        ordered[lower] + (ordered[upper] - ordered[lower]) * (index - lower), 2
    )


async def benchmark(args, data: CaseFile) -> dict[str, Any]:
    lock = asyncio.Semaphore(args.concurrency)

    async def bounded(case: Case):
        async with lock:
            return await run_case(args.url, case)

    for _ in range(args.warmup):
        await asyncio.gather(*(bounded(case) for case in data.cases))
    start = perf_counter()
    rows = await asyncio.gather(
        *(bounded(case) for _ in range(args.repetitions) for case in data.cases)
    )
    duration = perf_counter() - start
    latencies = [row["latency_ms"] for row in rows]
    successes = sum(row["success"] for row in rows)
    by_tool: dict[str, list[float]] = {}
    for row in rows:
        for tool in row["tool_times"]:
            by_tool.setdefault(tool["name"], []).append(tool["latency_ms"])
    return {
        "kind": "scripted_mcp",
        "source": data.source,
        "dataset_version": data.dataset_version,
        "runtime": {
            "platform": platform.platform(),
            "python": platform.python_version(),
            "logical_cpus": os.cpu_count(),
            "database_location": args.database_location,
            "source_commit": subprocess.check_output(
                ["git", "rev-parse", "HEAD"], text=True
            ).strip(),
            "working_tree_dirty": bool(
                subprocess.check_output(
                    ["git", "status", "--porcelain"], text=True
                ).strip()
            ),
        },
        "configuration": {
            "concurrency": args.concurrency,
            "repetitions": args.repetitions,
            "warmup_runs_per_case": args.warmup,
            "server": args.server_label,
        },
        "summary": {
            "samples": len(rows),
            "successes": successes,
            "error_rate": (len(rows) - successes) / len(rows),
            "constraint_violations": sum(row["constraint_violations"] for row in rows),
            "mean_tool_calls": statistics.mean(row["tool_calls"] for row in rows),
            "p50_ms": percentile(latencies, 50),
            "p95_ms": percentile(latencies, 95),
            "p99_ms": percentile(latencies, 99),
            "cases_per_second": round(len(rows) / duration, 2),
            "model_calls": 0,
            "llm_inference_usd": 0,
            "failure_types": dict(
                Counter(reason for row in rows for reason in row["failures"])
            ),
        },
        "samples": rows,
        "tool_latency_ms": {
            name: {
                "samples": len(samples),
                "p50": percentile(samples, 50),
                "p95": percentile(samples, 95),
                "p99": percentile(samples, 99),
            }
            for name, samples in sorted(by_tool.items())
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:8000")
    parser.add_argument(
        "--cases",
        type=Path,
        default=Path(__file__).parent / "cases" / "development.json",
    )
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--concurrency", type=int, default=1, choices=range(1, 21))
    parser.add_argument("--repetitions", type=int, default=1, choices=range(1, 101))
    parser.add_argument("--warmup", type=int, default=0, choices=range(0, 21))
    parser.add_argument("--database-location", default="unspecified")
    parser.add_argument("--server-label", default="unspecified")
    args = parser.parse_args()
    args.url = args.url.rstrip("/")
    endpoint = urlsplit(args.url)
    if (
        endpoint.username
        or endpoint.password
        or endpoint.query
        or endpoint.fragment
        or endpoint.path
    ):
        parser.error(
            "Provide a base server URL without credentials, path, query or fragment."
        )
    if not endpoint.hostname or (
        endpoint.scheme != "https"
        and endpoint.hostname not in {"localhost", "127.0.0.1", "::1"}
    ):
        parser.error("Remote evaluation requires HTTPS.")
    data = CaseFile.model_validate_json(args.cases.read_bytes())
    if data.schema_version != 1:
        parser.error("Unsupported case schema version.")
    report = asyncio.run(benchmark(args, data))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report["summary"], indent=2))
    if report["summary"]["error_rate"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
