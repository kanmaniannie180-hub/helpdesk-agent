"""MCP server: read-only access to the employee database over streamable HTTP.

It exposes narrow, typed tools instead of a generic run_sql tool, so a prompt
injection that reaches the model still cannot make it read salaries or write.
The database role backs this up: it can only SELECT from four views.
"""
import logging
import os
import re
from datetime import date
from decimal import Decimal

import psycopg
from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from psycopg.rows import dict_row
from starlette.responses import JSONResponse

log = logging.getLogger("employee-db")
DB_URL = os.environ["MCP_DATABASE_URL"]
PORT = int(os.getenv("MCP_PORT", "8001"))
# Host-header allowlist (DNS-rebinding protection).
HOSTS = os.getenv("MCP_ALLOWED_HOSTS", f"localhost:{PORT},127.0.0.1:{PORT},mcp:{PORT}").split(",")

mcp = FastMCP(
    "employee-db",
    host=os.getenv("MCP_HOST", "127.0.0.1"),
    port=PORT,
    stateless_http=True,
    transport_security=TransportSecuritySettings(
        enable_dns_rebinding_protection=True, allowed_hosts=HOSTS
    ),
)


def _clean(value):
    if isinstance(value, Decimal):
        return float(value)
    return value.isoformat() if isinstance(value, date) else value


def query(sql: str, params: tuple) -> list[dict]:
    try:
        with psycopg.connect(DB_URL, row_factory=dict_row, connect_timeout=5) as conn:
            return [{k: _clean(v) for k, v in row.items()} for row in conn.execute(sql, params)]
    except psycopg.Error:
        # Tool errors are sent to the model, so keep SQL and hostnames in the log only.
        log.exception("query failed")
        raise RuntimeError("the employee database is unavailable") from None


def check_id(employee_id: str) -> str:
    eid = employee_id.strip().upper().replace("-", "").replace(" ", "")
    if not re.fullmatch(r"E\d{3,6}", eid):
        raise ValueError("employee_id must look like E102")
    if not query("SELECT 1 AS ok FROM hr.v_employees WHERE employee_id = %s", (eid,)):
        raise ValueError(f"No employee with ID {eid}")
    return eid


@mcp.tool()
def get_employee(employee_id: str) -> dict:
    """Job title, department, manager, location and start date for one employee ID (e.g. E102)."""
    eid = check_id(employee_id)
    return query("SELECT * FROM hr.v_employees WHERE employee_id = %s", (eid,))[0]


@mcp.tool()
def find_employees(name: str = "", department: str = "") -> dict:
    """Find employees by part of their name and/or department. Use this to turn a name into an ID."""
    rows = query(
        "SELECT employee_id, full_name, department, job_title FROM hr.v_employees "
        "WHERE full_name ILIKE %s AND department ILIKE %s ORDER BY employee_id LIMIT 20",
        (f"%{name.strip()}%", f"%{department.strip()}%"),
    )
    return {"count": len(rows), "employees": rows}


@mcp.tool()
def get_leave_balance(employee_id: str) -> dict:
    """Leave entitled, carried over, used and remaining, in days, per leave type, for one employee."""
    eid = check_id(employee_id)
    rows = query(
        "SELECT leave_year, leave_type, entitled, carried, used, remaining FROM hr.v_leave "
        "WHERE employee_id = %s AND leave_year = "
        "(SELECT max(leave_year) FROM hr.v_leave WHERE employee_id = %s) ORDER BY leave_type",
        (eid, eid),
    )
    return {"employee_id": eid, "balances": rows}


@mcp.tool()
def list_leave_requests(employee_id: str) -> dict:
    """An employee's leave requests with dates, status and note, newest first."""
    eid = check_id(employee_id)
    rows = query(
        "SELECT leave_type, start_date, end_date, status, note FROM hr.v_leave_requests "
        "WHERE employee_id = %s ORDER BY start_date DESC LIMIT 20", (eid,))
    return {"employee_id": eid, "requests": rows}


@mcp.tool()
def list_assets(employee_id: str) -> dict:
    """IT equipment (laptops, monitors) issued to an employee, with asset tag and issue date."""
    eid = check_id(employee_id)
    rows = query(
        "SELECT asset_tag, kind, model, issued_on FROM hr.v_assets WHERE employee_id = %s "
        "ORDER BY issued_on DESC", (eid,))
    return {"employee_id": eid, "assets": rows}


@mcp.custom_route("/health", methods=["GET"])
async def health(_request):
    return JSONResponse({"ok": True})


if __name__ == "__main__":
    mcp.run(transport="streamable-http")
