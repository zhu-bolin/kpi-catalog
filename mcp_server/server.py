"""Read-only MCP server (stdio) that answers questions about the KPI catalog with source citations.

    python -m mcp_server                       # serve public + internal KPIs (default)
    python -m mcp_server --max-tier confidential

The access tier is a startup setting only (--max-tier, or the KPI_CATALOG_MAX_TIER environment
variable; the flag wins). No tool takes a tier argument, so the model cannot change it.
"""
from __future__ import annotations

import argparse
import os
from typing import Any

from mcp.server import MCPServer
from mcp.types import ToolAnnotations

from .catalog_service import DEFAULT_MAX_TIER, TIERS, CatalogService

READ_ONLY = ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False)

INSTRUCTIONS = """\
Answers questions about an enterprise KPI catalog built from legacy delivery and commercial reports.
Every factual result carries a `citations` list of {path, lines, text} read from the repo at call time;
quote or cite them in your answer. Use search_kpis first when you do not know the KPI id. A result with
status "not_found" means the catalog does not contain it; do not guess. A result with status "restricted"
means the KPI is above this server's access tier; say that access is restricted and give no details."""


def build_server(max_tier: str = DEFAULT_MAX_TIER) -> MCPServer:
    catalog = CatalogService(max_tier=max_tier)
    mcp = MCPServer("kpi-catalog", instructions=INSTRUCTIONS)

    @mcp.tool(annotations=READ_ONLY)
    def search_kpis(query: str) -> dict[str, Any]:
        """Find KPIs by keywords. Matches the KPI name, definition, formula description, dimensions
        and notes, and returns ranked KPI ids with their names and one-line definitions. Use this first
        when you only know what a metric is about (for example "late deliveries" or "review score")."""
        return catalog.search_kpis(query)

    @mcp.tool(annotations=READ_ONLY)
    def get_kpi(kpi_id: str) -> dict[str, Any]:
        """Full catalog entry for one KPI (id like KPI-002): definition, formula in words and SQL,
        grain, dimensions, filters, unit, placeholder owner, verification status and method, the
        ids of any registered conflicts, and the catalog's notes (edge cases such as zero-weight or
        missing values, and caveats)."""
        return catalog.get_kpi(kpi_id)

    @mcp.tool(annotations=READ_ONLY)
    def explain_rule(kpi_id: str) -> dict[str, Any]:
        """The business rules behind one KPI: each filter or exclusion (which orders are in or out)
        and each row-level rule it depends on (for example how lateness is derived), with the source
        lines that implement each one."""
        return catalog.explain_rule(kpi_id)

    @mcp.tool(annotations=READ_ONLY)
    def list_conflicts(kpi_id: str) -> dict[str, Any]:
        """Registered conflicts for one KPI: which two reports calculate it differently, both values,
        the difference (report B minus report A) and its type (grain, filter, date basis, numerator,
        denominator), the explanation and the draft recommendation, from the conflicts register."""
        return catalog.list_conflicts(kpi_id)

    @mcp.tool(annotations=READ_ONLY)
    def trace_source(kpi_id: str) -> dict[str, Any]:
        """Every place one KPI is calculated or gets an input from: report name, role, the expression,
        and the actual source lines read from the file (SQL views, Python ETL, Power BI DAX, and the
        SIMULATED legacy team reports)."""
        return catalog.trace_source(kpi_id)

    return mcp


def max_tier_from_startup(argv: list[str] | None = None) -> str:
    """The access tier, from --max-tier or KPI_CATALOG_MAX_TIER (flag wins). Read once, at startup."""
    ap = argparse.ArgumentParser(prog="python -m mcp_server", description=__doc__.splitlines()[0])
    ap.add_argument("--max-tier", choices=TIERS, default=None,
                    help=f"highest sensitivity tier to serve (default {DEFAULT_MAX_TIER})")
    tier = ap.parse_args(argv).max_tier or os.environ.get("KPI_CATALOG_MAX_TIER") or DEFAULT_MAX_TIER
    if tier not in TIERS:
        ap.error(f"KPI_CATALOG_MAX_TIER must be one of {TIERS}, got {tier!r}")
    return tier


def main(argv: list[str] | None = None) -> None:
    build_server(max_tier_from_startup(argv)).run()
