---
name: release-rollback
description: Rolls a store service back to the release it ran before, when a new release has made it fail. Use when an incident began after a deployment and a change in that release explains it.
metadata:
  owner: platform-team
  version: "1.0"
---

# Release rollback

1. Read the service's release history. Note the release it runs now and
   the release it ran before; only a version in that history is a valid target.
2. Read the diff from the release before to the release now, and look for a
   change that explains the failure. The diagnosis sees only symptoms: it may
   blame a slow dependency when the release is what stopped waiting for it.
3. If a change explains the failure, propose exactly one action, in this shape
   and no other:
   {"action": "rollback", "service": "<service>", "to_version": "<release before>", "incident": "<incident>"}
4. Never propose a version newer than the one the service runs, and never
   one missing from the history.
5. If no change in the diff explains the failure, propose nothing and escalate
   to a person.
