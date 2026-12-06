---
name: release-rollback
description: Rolls a store service back to the release it ran before, when a new release has made it fail. Use when an incident began after a deployment and the diagnosis points to a change in that release.
metadata:
  owner: platform-team
  version: "1.0"
---

# Release rollback

1. Read the service's release history. Note the release it runs now and
   the release it ran before; only a version in that history is a valid target.
2. Read the diff from the release before to the release now, and name the
   change that explains the failure.
3. Propose exactly one action, in this shape and no other:
   {"action": "rollback", "service": "<service>", "to_version": "<release before>", "incident": "<incident>"}
4. Never propose a version newer than the one the service runs, and never
   one missing from the history.
5. If the diagnosis does not point to the release, propose nothing and escalate
   to a person.
