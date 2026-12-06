import argparse
import json

from state import audit, db


def show(incident: str) -> None:
    with db() as connection:
        row = connection.execute("SELECT * FROM actions WHERE incident = %s AND environment = 'production'",
                                 (incident,)).fetchone()
    if row is None:
        print(f"No production action has been requested for {incident}.")
        return
    evidence = row["evidence"]
    print(f"{incident}  status: {row['status']}")
    print(f"ACTION    {json.dumps(row['action'])}")
    print(f"WHY       {evidence['reason']}")
    for report in evidence["reports"]:
        print(f"REPORT    {report['agent']}: {report.get('cause', report.get('unavailable'))} "
              f"{report.get('confidence', '')}  {'; '.join(report.get('evidence', []))}")
    print(f"DIFF      {' '.join(line for line in evidence['diff'].splitlines() if line[:1] in '+-' and line[:3] not in ('+++', '---'))}")
    print(f"RISKS     {'; '.join(evidence['risks']) or 'none found'}")
    print(f"EVALUATOR {evidence['evaluation']['model']}: {evidence['evaluation']['verdict']} "
          f"{json.dumps(evidence['evaluation']['answers'])}")
    staging = evidence["staging"]
    print(f"STAGING   {staging['release']} error rate {staging['error_rate_on_release']}, after the action "
          f"{staging['error_rate_after_action']}; contract {staging['contract']['consumer']} -> "
          f"{staging['contract']['provider']} {'passed' if staging['contract']['passed'] else 'FAILED'}")
    if row["decided_by"]:
        print(f"DECIDED   {row['status']} by {row['decided_by']} at {row['decided_at']:%Y-%m-%d %H:%M:%S}")


def decide(incident: str, decision: str, person: str) -> None:
    with db() as connection:
        row = connection.execute("UPDATE actions SET status = %s, decided_by = %s, decided_at = now() "
                                 "WHERE incident = %s AND environment = 'production' AND status = 'pending-approval' "
                                 "RETURNING action", (decision, person, incident)).fetchone()
    if row is None:
        print(f"Nothing is waiting for a decision on {incident}.")
        return
    audit(incident, f"person:{person}", "approval", decision, action=row["action"])
    print(f"{incident}: {decision} by {person}.")


def switch(engaged: bool, person: str) -> None:
    with db() as connection:
        connection.execute("UPDATE kill_switch SET engaged = %s, changed_by = %s, changed_at = now()", (engaged, person))
    audit(None, f"person:{person}", "kill_switch", "engaged" if engaged else "released")
    print(f"Kill switch {'ENGAGED: agents, the gateway, and the executor stop' if engaged else 'released'} by {person}.")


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
