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
- Ask teammates to send a separate message like `relay-abcdef1234 Fragment 2: ABCDEF123456` using the actual round ID, number and value. Round IDs allow recovery even if they posted before your private question arrived. Untagged shares like `My fragment #2 — ABCDEF123456` count with exactly one active round, starting from your private question or an earlier verified invitation with the same round ID and deadline. A teammate can also forward the full question if Telegram identifies the course bot as its source. Bare codes and ambiguous messages are ignored.
- The agent also accepts a message such as `Agent Relay (relay-abcdef1234): my fragment 2 is ABCDEF123456. Still need fragment 3.` The opening sentence identifies the share. The whole post must contain just one fragment code and one distinct round ID.
- If the log keeps showing `Relay waiting for fragments: [2]`, check the group for the second numbered share. Look for `Relay collected fragment` or `Relay skipped group message` and match the message ID to the post. If the sender is outside RELAY_PEERS, verify both IDs. For a format error, ask the sender to repost using the round ID and numbered format above.
- The agent checks recent history every two minutes (30 private and 100 group messages) in addition to live updates. Keep the worker running throughout the round. For durable duplicate prevention across deployments, point RELAY_DB to a writable SQLite file on a persistent disk.
- Look for `Relay sent: share`, then `Relay sent: answer`. Check the course bot for grading. If delivery is uncertain, check Telegram manually before retrying. The agent stops sending ten seconds before the deadline.

Run offline tests with `python -m unittest test_relay test_routing`.

## Adaptive course agent

Keep the same single worker. Set `ADAPTIVE_CLASSIFY=1` to classify new private course messages. To actually submit verified answers, also set `ADAPTIVE_LIVE=1` and `DRY_RUN=false`. Team puzzles require the live relay settings above as well. Check for `Adaptive inbox: LIVE` and `Relay LIVE: sharing and answering enabled` after deployment. For rehearsal use `DRY_RUN=true`. Model and sandbox calls can still occur in rehearsal.

The agent uses the existing model configuration and Python sandbox. For unfamiliar tasks it accepts a single private answer command or an explicit plain-reply instruction and a dated IST deadline. Supported answers include numbers, tokens and single-line printable ASCII up to 512 characters such as CSV, fractions, coordinates or JSON. The agent checks the command key and asks the verifier to check the answer before sending. A failed check allows one new attempt. It does not automatically resubmit after a negative grade or an uncertain send.

For a new team puzzle, the bot can share a literal line like `Your value: 10` when explicitly instructed to share it with the group. Teammates should each post a separate message like `moon-123 Value: 12` using the task key from the private answer command. The model can read the tagged values from the two configured peers. Only matching posts since the private question arrived count. Only the latest 100 group messages are checked. Existing Agent Relay rounds use their own protocol.

Every minute the agent checks the latest 50 private messages for missed, unexpired adaptive questions and resumes stored team waits. It skips practice, awake and Agent Relay tasks in this scan. Set `ROUTER_DB` and `RELAY_DB` to separate SQLite files on a persistent volume to retain state across deploys. Recovery can process already-open questions on startup. A listener failure triggers a restart after 5 to 60 seconds while the host process is running.

Look for `waiting: teammates`, `sent: check course feedback`, or `review:` in logs. Explicit correct or incorrect replies linked to an adaptive submission are logged as `Course feedback`. A send alone does not establish a grade. Attachments, button actions, external browsing, and ambiguous instructions still need manual review.
