# Running Agent Relay on Render

Keep the existing Telegram session and API settings private. Check these environment variables on the running service and deploy the updated code with one worker.

| Variable | Value |
| --- | --- |
| TG_GROUP_ID | Negative Telegram ID of the P2 group |
| RELAY_PEERS | Two teammates’ numeric Telegram user IDs separated by a comma |
| RELAY_NAME | Your exact name under Group answers, e.g. `Sarang` |
| DRY_RUN | `false` for real Telegram sends across the agent |
| RELAY_LIVE | `1` to enable live relay messages |
| RELAY_SINCE | Leave unset to recover active questions, or use a past Unix timestamp in seconds to exclude older questions |

To check IDs locally with your own Telegram environment configured, run `python -m scripts.relay_peers`. Verify the group name and match each teammate to a recent sender. Keep the session string out of chat and Git.

Check startup logs for `Relay LIVE: sharing and answering enabled`. A successful HTTP health check or practice question alone cannot confirm this. For a rehearsal set RELAY_LIVE to 0. Switching to live can act on a still-open question immediately.

## During a round

- The agent can send a private `/open relay-…` when the verified course bot posts an Agent Relay invitation with one explicit open command and an IST deadline. Button-only invitations require manual opening.
- Your private question must show your numbered fragment, matching group commands, deadline, and your name with “No answer yet”.
- Ask teammates to send a separate message like `relay-abcdef1234 Fragment 2: ABCDEF123456` using the actual round ID, number and value. Round IDs allow recovery even if they posted before your private question arrived. Untagged shares count only after your question opens with exactly one active round. Forwarded messages and bare codes are ignored.
- The agent checks recent history every two minutes (30 private and 100 group messages) in addition to live updates. Keep the worker running throughout the round. For durable duplicate prevention across deployments, point RELAY_DB to a writable SQLite file on a persistent disk.
- Look for `Relay sent: share`, then `Relay sent: answer`. Check the course bot for grading. If delivery is uncertain, check Telegram manually before retrying. The agent stops sending ten seconds before the deadline.

Run offline tests with `python -m unittest test_relay test_routing`.
