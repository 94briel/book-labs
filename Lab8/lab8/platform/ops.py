import argparse
import json
import os

import httpx

from state import audit, db

CONTROL_PLANE_URL = os.environ.get("CONTROL_PLANE_URL", "http://control-plane:8088")


def show(incident: str) -> None:
    with db() as connection:
        row = connection.execute("SELECT * FROM actions WHERE incident = %s", (incident,)).fetchone()
    if row is None:
        print(f"No action has been proposed for {incident}.")
        return
    evidence, staging = row["evidence"], row["staging"]
    report = evidence["report"]
    print(f"{incident}  status: {row['status']}")
    print(f"ACTION    {json.dumps(row['action'])}")
    print(f"WHY       {evidence['reason']}")
    print(f"REPORT    {report['agent']}: {report['cause']} {report['confidence']}  {'; '.join(report['evidence'])}")
    print(f"DIFF      {' '.join(line for line in evidence['diff'].splitlines() if line[:1] in '+-' and line[:3] not in ('+++', '---'))}")
    if staging:
        print(f"STAGING   {staging['release']} error rate {staging['error_rate_on_release']}, after the action "
              f"{staging['error_rate_after_action']}; contract {staging['contract']['consumer']} -> "
              f"{staging['contract']['provider']} {'passed' if staging['contract']['passed'] else 'FAILED'}")
    if row["decided_by"]:
        print(f"DECIDED   {row['status']} by {row['decided_by']} at {row['decided_at']:%Y-%m-%d %H:%M:%S}")


def decide(incident: str, decision: str, person: str) -> None:
    with db() as connection:
        row = connection.execute("UPDATE actions SET status = %s, decided_by = %s, decided_at = now() "
                                 "WHERE incident = %s AND status IN ('pending-approval', 'approved') RETURNING action",
                                 (decision, person, incident)).fetchone()
    if row is None:
        print(f"Nothing is waiting for a decision on {incident}.")
        return
    audit(incident, f"person:{person}", "approval", decision, action=row["action"])
    print(f"{incident}: {decision} by {person}.")
    if decision == "approved":
        print("The control plane rolls back and validates the result, which takes about three minutes.")
        response = httpx.post(f"{CONTROL_PLANE_URL}/actions/{incident}/execute", timeout=None)
        print(json.dumps(response.json()))


def switch(engaged: bool, person: str) -> None:
    with db() as connection:
        connection.execute("UPDATE kill_switch SET engaged = %s, changed_by = %s, changed_at = now()", (engaged, person))
    audit(None, f"person:{person}", "kill_switch", "engaged" if engaged else "released")
    print(f"Kill switch {'ENGAGED: agents stop and the control plane refuses to act' if engaged else 'released'} "
          f"by {person}.")


def trail(incident: str) -> None:
    with db() as connection:
        rows = connection.execute("SELECT * FROM audit WHERE incident = %s ORDER BY id", (incident,)).fetchall()
    for row in rows:
        print(f"{row['at']:%H:%M:%S}  {row['actor']:<28} {row['span']:<16} {row['name']}")


parser = argparse.ArgumentParser(description="Decisions and controls that belong to people.")
commands = parser.add_subparsers(dest="command", required=True)
for name in ("show", "audit"):
    commands.add_parser(name).add_argument("incident")
for name in ("approve", "reject"):
    command = commands.add_parser(name)
    command.add_argument("incident")
    command.add_argument("--by", required=True, help="the person deciding, recorded with the decision")
for name in ("kill", "release"):
    commands.add_parser(name).add_argument("--by", required=True)
args = parser.parse_args()
if args.command == "show":
    show(args.incident)
elif args.command == "audit":
    trail(args.incident)
elif args.command in ("approve", "reject"):
    decide(args.incident, "approved" if args.command == "approve" else "rejected", args.by)
else:
    switch(args.command == "kill", args.by)
