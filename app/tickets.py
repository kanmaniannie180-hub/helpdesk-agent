"""Mock ticketing system: appends to a JSON Lines file."""
import json
import threading
from datetime import datetime, timezone
from typing import Literal

from langchain_core.tools import tool

from . import config
from .guardrails import redact_pii

_lock = threading.Lock()


@tool
def create_ticket(summary: str, category: Literal["HR", "IT"],
                  priority: Literal["low", "normal", "high"] = "normal",
                  employee_id: str | None = None) -> dict:
    """Create a helpdesk ticket. Call only when the user asks for a ticket or agrees to one."""
    path = config.TICKETS_FILE
    with _lock:
        path.parent.mkdir(parents=True, exist_ok=True)
        count = len(path.read_text(encoding="utf-8").splitlines()) if path.exists() else 0
        ticket = {"ticket_id": f"HD-{1001 + count}", "summary": redact_pii(summary)[0][:300],
                  "category": category, "priority": priority, "employee_id": employee_id,
                  "status": "open", "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
        with path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(ticket) + "\n")
    return ticket
