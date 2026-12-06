import argparse
from datetime import date

import httpx

from agent import show

parser = argparse.ArgumentParser(description="Search the agreements as one identity would.")
parser.add_argument("question")
parser.add_argument("--label", choices=["carrier", "payments"], required=True)
parser.add_argument("--as", dest="identity", required=True, help="the name the caller gives the retrieval service")
parser.add_argument("--on", type=date.fromisoformat, default=date.today(), help="the day the clauses were in effect")
args = parser.parse_args()
response = httpx.get("http://localhost:8000/search", headers={"X-Agent-Identity": args.identity}, timeout=60,
                     params={"q": args.question, "label": args.label, "on": str(args.on), "k": 3})
show("SEARCH", f"as {args.identity}, label {args.label}, clauses in effect on {args.on}: {args.question}")
if response.is_error:
    show("REFUSED", f"{response.status_code} {response.json()['detail']}")
for clause in [] if response.is_error else response.json():
    show(clause["distance"], f"{clause['agreement']} v{clause['version']} §{clause['clause']} {clause['title']}, in effect "
                             f"{clause['effective_from']} to {clause['effective_to'] or 'now'}, ingested "
                             f"{clause['ingested_at'][:19].replace('T', ' ')} UTC")
    show("", clause["text"])
