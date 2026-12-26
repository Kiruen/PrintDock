"""One bounded, incremental pull. Preview by default; no automatic retries."""

import argparse
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from tempfile import NamedTemporaryFile

import httpx

from .application import Rejected
from .bridge import Bridge, local_base
from .insights.rules import DEFAULTS


def read_batch(source, token, after, *, transport=None):
    # Send the read-only PrintDock token exclusively to the configured service.
    with httpx.Client(transport=transport, timeout=8, follow_redirects=False, trust_env=False) as client:
        response = client.get(
            local_base(source) + "/api/events",
            params={"after": after, "limit": 100},
            headers={"Authorization": f"Bearer {token}"},
        )
        response.raise_for_status()
        rows = response.json()
    if not isinstance(rows, list) or len(rows) > 100:
        raise ValueError("invalid events list")
    if not after:
        # The API's bootstrap request returns the most recent events in reverse.
        rows.reverse()
    for row in rows:
        if (
            not isinstance(row, dict)
            or type(row.get("id")) is not int
            or not after < row["id"] < 2**63
            or not isinstance(row.get("kind"), str)
            or type(row.get("ts")) is not int
            or not 0 < row["ts"] < 2**32
            or not isinstance(row.get("printer_id"), str)
            or not re.fullmatch(r"[a-zA-Z0-9_-]{1,48}", row["printer_id"])
        ):
            raise ValueError("invalid event")
        after = row["id"]
    return rows


def save_cursor(cursor, event_id):
    cursor.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile("w", dir=cursor.parent, delete=False) as tmp:
        tmp.write(str(event_id))
    Path(tmp.name).replace(cursor)


def sync(source, token, cursor, kinds, *, target=None, transport=None):
    after = int(cursor.read_text("ascii")) if cursor.exists() else 0
    if not 0 <= after < 2**63:
        raise ValueError("invalid cursor")
    rows = read_batch(source, token, after, transport=transport)
    count = 0
    for row in rows:
        kind = row["kind"]
        if kind in kinds and kind in DEFAULTS:
            when = datetime.fromtimestamp(row["ts"], timezone.utc).isoformat(timespec="seconds")
            # Never copy free-form event messages, filenames or other fields.
            text = f"{when} · {DEFAULTS[kind].name} · #{row['id']}"
            if target is not None:
                target.archive(row["printer_id"], text)
            print(row["printer_id"], text)
            count += 1
        if target is not None:
            save_cursor(cursor, row["id"])
    return count


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True, help="PrintDock loopback or Tailscale origin")
    parser.add_argument("--cursor", type=Path, default=Path.home() / ".printdock/events.cursor")
    parser.add_argument("--kind", choices=DEFAULTS, action="append")
    parser.add_argument("--commit", action="store_true", help="Write notes to local Bridge")
    args = parser.parse_args()
    token = os.environ.get("PRINTDOCK_READ_TOKEN")
    if not token:
        parser.error("set PRINTDOCK_READ_TOKEN")
    try:
        if args.commit and not os.environ.get("PRINTDOCK_BRIDGE"):
            parser.error("set PRINTDOCK_BRIDGE before committing")
        target = Bridge(os.environ["PRINTDOCK_BRIDGE"]) if args.commit else None
        count = sync(
            args.source,
            token,
            args.cursor,
            args.kind or ["completed", "failed", "fault", "hms"],
            target=target,
        )
    except (ValueError, OSError, httpx.HTTPError, Rejected):
        parser.exit(
            1, "Sync interrupted. Verify connection, cursor and desktop records before retrying.\n"
        )
    print("Archived:" if args.commit else "Preview only:", count)


if __name__ == "__main__":
    main()
