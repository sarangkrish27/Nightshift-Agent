# NightShift Agent · TDS Telegram assistant

NightShift Agent is a Python assistant for the **Tools in Data Science (TDS) P2 project at IIT Madras**. It listens for course questions on Telegram, solves supported tasks, and coordinates three-person Agent Relay rounds. It can recover some missed questions and unfinished rounds when the process restarts.

The assistant signs in through **your Telegram user account** using Telethon. Live replies appear under your name. Start in dry-run mode, use it only where automation is permitted, and keep the session string private.

[Quick start](#quick-start) · [Configuration](#configuration) · [Agent Relay](#agent-relay) · [Deployment](#deployment) · [Troubleshooting](#troubleshooting) · [Tests](#tests)

## How it works

A dedicated Python handler manages the fixed Agent Relay protocol. Other routes use an AI model, with access to an isolated Python sandbox for computation. The route determines which checks apply before a message leaves the account.

| Incoming message | What the agent does |
| --- | --- |
| Agent Relay invitation or fragment | Checks identities, round ID, deadline and numbered shares. Assembles the answer in numerical order without a model call. |
| Practice test or recognized “Agent, are you awake?” question | Uses the original AI solver. Practice hashes must match a Python tool result. |
| Other private course question | When enabled, classifies the message, solves eligible tasks, checks the answer format and asks a verifier to review the result. |
| Supported team puzzle outside Agent Relay | Collects tagged values from both configured teammates and makes them available to the solver. |
| Mention in the configured P2 group | Non-relay mentions can reach the original solver and receive a public group reply. |
| Notice or unsupported adaptive request | Records a status for review. No automatic personal alert is sent. |

~~~mermaid
flowchart TD
    A[Telegram update] --> B{Message type}
    B -->|Agent Relay| C[Check round and collect fragments]
    B -->|Practice, awake or group mention| D[Original solver]
    B -->|Other private course message| E[Adaptive classifier]
    E -->|Notice or unclear| F[Record for review]
    E -->|Supported task| G[AI solver]
    E -->|Team task| H[Collect two tagged contributions]
    H -->|Ready| G
    H -->|Missing data| I[(Save wait in SQLite)]
    I -->|Recovery poll| H
    G --> J[Validate and verify]
    C --> K{Live sending enabled?}
    D --> K
    J -->|Verified| K
    K -->|Yes| L[Send through Telethon]
    K -->|No| M[Dry run]
~~~

## Quick start

Use Python 3.11 to match the Docker image. Run the following commands from the repository root in a Bash shell.

### 1. Install dependencies

~~~bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
~~~

### 2. Create a local environment file

Obtain your Telegram application ID and hash from [Telegram API development tools](https://my.telegram.org/apps). Create a file named `.env` in the project root. The examples below contain placeholders only. Replace the values in stages as you complete setup.

~~~dotenv
# Telegram user account
TG_API_ID=
TG_API_HASH=
TG_SESSION_STRING=
TG_BOT=tdsiitmbot
TG_GROUP_ID=

# Start with all Telegram sends disabled
DRY_RUN=true
ADAPTIVE_CLASSIFY=1
ADAPTIVE_LIVE=0
RELAY_LIVE=0

# P2 group
RELAY_NAME=
RELAY_PEERS=
RELAY_SINCE=

# AI provider and Python sandbox
GEMINI_API_KEY=
GEMINI_MODEL=
E2B_API_KEY=
~~~

The repository ignores `.env`, local session files and SQLite databases. Keep them out of commits, issue reports, screenshots and shared logs. On Linux or macOS, restrict local access with `chmod 600 .env`.

### 3. Authenticate locally

Fill in `TG_API_ID` and `TG_API_HASH`, then run the session helper in a private terminal.

~~~bash
python -m scripts.create_session
~~~

Complete Telegram's sign-in prompts. Copy the printed session string into `TG_SESSION_STRING`. **Anyone with this string may be able to use your signed-in account.** If it leaks, revoke the affected session in Telegram's device settings and create a new one.

### 4. Identify the group and teammates

~~~bash
python -m scripts.list_chats
~~~

Find the P2 group and copy its **negative** numeric ID into `TG_GROUP_ID`. Then run the peer lookup.

~~~bash
python -m scripts.relay_peers
~~~

Verify the group name and match the two teammates to their recent messages. Enter their positive numeric IDs as a comma-separated pair, for example `RELAY_PEERS=111111111,222222222`. Exclude yourself and the course bot. Set `RELAY_NAME` to your name as printed under **Group answers** in the private question.

The lookup scans the latest 100 group messages. A teammate who has not posted recently may be absent from the output.

### 5. Configure AI and start the service

For Gemini, set both `GEMINI_API_KEY` and `GEMINI_MODEL` to values available to your account. AI Pipe is an alternative described below. Set `E2B_API_KEY` for tasks that require Python execution.

~~~bash
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --workers 1
~~~

Check the terminal for `Adaptive inbox: dry run` and `Relay DRY RUN`. A disabled relay message means the identity or group configuration needs attention. In a second terminal, check the web endpoint.

~~~bash
curl -i http://127.0.0.1:8000/
~~~

A ready listener returns HTTP 200 and `{"status":"running"}`. HTTP 503 indicates that the listener is unavailable or starting up. The endpoint does not test AI credentials, sandbox access, grading or live-send permissions.

> **Dry run still connects to Telegram.** It reads messages and can call external models and E2B, which may incur charges. Use the [offline tests](#tests) for a rehearsal without a Telegram connection.

## Configuration

### Sending controls

| Variable | Default | Effect |
| --- | --- | --- |
| `DRY_RUN` | `true` | Only `false` permits real Telegram sends. This also enables the original solver for recognized questions and group mentions. |
| `ADAPTIVE_CLASSIFY` | `0` | Set to `1` to classify unfamiliar private messages and run adaptive history recovery. |
| `ADAPTIVE_LIVE` | `0` | Set to `1` to allow verified adaptive submissions when classification is enabled and dry run is off. |
| `RELAY_LIVE` | Off | Set to `1` or `true` to allow opening, sharing and answering relay rounds when dry run is off. |

To enable all supported routes after rehearsal, set the following values and restart **one** service instance.

~~~dotenv
DRY_RUN=false
ADAPTIVE_CLASSIFY=1
ADAPTIVE_LIVE=1
RELAY_LIVE=1
~~~

Check for `Adaptive inbox: LIVE` and `Relay LIVE: sharing and answering enabled`. Switching to live mode can act on still-open questions immediately. Disable all sends with `DRY_RUN=true` and restart.

### Account, provider and storage settings

| Variable | Purpose |
| --- | --- |
| `TG_API_ID`, `TG_API_HASH`, `TG_SESSION_STRING` | Required Telegram credentials for the user session. |
| `TG_BOT` | Defaults to `tdsiitmbot`. Startup checks the resolved bot identity. |
| `TG_GROUP_ID` | Required numeric P2 group ID. Include the minus sign. |
| `RELAY_NAME`, `RELAY_PEERS` | Required for relay and team collection. Leave unset to disable those features. |
| `RELAY_SINCE` | Optional past Unix timestamp in seconds for live relay recovery. Leave blank to include still-open rounds. |
| `GEMINI_API_KEY`, `GEMINI_MODEL` | Gemini credentials and model ID. The selected model must support tool calls. |
| `AIPIPE_TOKEN`, `AIPIPE_MODEL` | Optional AI Pipe provider. The default model is `openai/gpt-4.1-mini`. |
| `E2B_API_KEY` | Used by the E2B SDK for remote Python execution. The sandbox runs with internet access disabled. |
| `RELAY_DB` | Relay rounds, contributions and send records. Defaults to `~/.tds-relay/relay.db`. |
| `ROUTER_DB` | Adaptive review records, pending tasks, deliveries and feedback. Defaults to `~/.tds-relay/inbox.db`. |

If both providers are configured, the client tries AI Pipe first and Gemini after supported API, connection or timeout failures. Course text and tool results may reach either configured provider. Keep the databases private because they can contain puzzle values and Telegram identifiers.

## Agent Relay

Each member receives one numbered fragment in a private chat. The assistant can open a verified invitation when it contains a single recognized open command and IST deadline. A button-only invitation requires manual opening.

The private question must include matching open and answer commands, a valid deadline, your fragment and your name marked **No answer yet**. The agent shares your fragment in the configured group and waits for one contribution from each teammate.

### Example round

The following values are fictional. Including the round ID makes shares easier to associate with the right question, even if a teammate posts first.

~~~text
You       relay-demo123 Fragment 1: AAAAAAAAAAAA
Peer B    relay-demo123 Fragment 3: CCCCCCCCCCCC
Peer A    relay-demo123 Fragment 2: BBBBBBBBBBBB
~~~

The agent orders the fragments by number and sends the group command below.

~~~text
/answer@tdsiitmbot relay-demo123 AAAAAAAAAAAA-BBBBBBBBBBBB-CCCCCCCCCCCC
~~~

Each teammate must also submit their own answer when the course requires all three members to answer.

### Which messages are recognized?

| Example | Handling |
| --- | --- |
| `relay-demo123 Fragment 2: BBBBBBBBBBBB` | Preferred format. Explicitly identifies the round. |
| `My fragment #2 — BBBBBBBBBBBB` | Accepted within a single active round's time window. |
| `2: BBBBBBBBBBBB` | Accepted under the same time-window rule. |
| `Agent Relay (relay-demo123): my fragment 2 is BBBBBBBBBBBB. Still need fragment 3.` | Reads the opening declaration and ignores the later request. |
| `BBBBBBBBBBBB` | Ignored because the fragment number is missing. |
| A teammate's combined `/answer` command | Ignored as a source of individual fragments. |

The parser expects numbers 1–3 and exactly 12 hexadecimal characters per code. It can recognize a copied question or a full forward attributed to the verified course bot. Arbitrary prose can still fail because this route uses Python patterns. If a share is missed, ask the teammate to repost using the preferred format.

The agent rechecks the original private question before sending and stops sending ten seconds before the deadline. Conflicting shares or uncertain delivery require manual review. See [RELAY.md](RELAY.md) for the operational checklist.

## Adaptive questions and team tools

For an unfamiliar private task, the classifier identifies the answer type and submission instructions. The route requires a dated IST deadline and either one recognized answer command or an explicit instruction to reply directly. For example, a question requesting three comma-separated values might produce `/answer moon-123 42,76,98`.

- **Computation** uses the `run_python` tool. The model can review results before producing a final answer.
- **Team tasks** use `read_group_messages` to provide matching puzzle contributions from both configured peers. For a task keyed `moon-123`, teammates can post `moon-123 Value: 12` and `moon-123 Value: 20`. This route checks the latest 100 group posts since the private question arrived.
- **Sharing** is controlled by the application. It can post a literal puzzle value such as `Your value: 10` when the question explicitly instructs the user to share it with the group.
- **Verification** checks the task key and answer format, then requests a separate model review. A failed check allows one more solve attempt. Structured answers support a single line of up to 512 printable ASCII characters with restrictions on commands, links and mentions.
- **Feedback** records recognized grading replies linked to adaptive submissions. A successful send alone does not establish a correct answer.

Attachments, external web interactions, button clicks, ambiguous tasks and unsupported multi-step workflows require human review. The verifier can also make mistakes.

## Deployment

### Docker

The [Dockerfile](Dockerfile) runs Uvicorn as a non-root user with one worker. Run the setup helpers locally before building because the image only copies the application package.

~~~bash
docker build -t p2-agent .
docker run --rm --name p2-agent --env-file .env -p 127.0.0.1:8000:8000 p2-agent
~~~

This example is for a temporary rehearsal. Its container-local database files disappear when the container is removed. Stop any local listener before starting the container with the same Telegram session.

### Render or another Docker host

1. Create a Docker web service from the repository using the root Dockerfile. The start command reads `PORT` and defaults to 8000.
2. Add the configuration through the host's environment settings. Keep credentials out of the image and repository.
3. Run one always-on instance with one worker. Configure the health check at `/`.
4. Mount writable persistent storage and set separate database paths, for example `RELAY_DB=/data/relay.db` and `ROUTER_DB=/data/inbox.db` if the mount is `/data`.
5. Check the dry-run logs, confirm identities, then enable the intended live routes and restart.

### Recovery behavior

| Component | Behavior |
| --- | --- |
| Agent Relay | Checks the latest 30 private and 100 group messages every two minutes alongside live updates. |
| Adaptive inbox | Checks the latest 50 private messages about once a minute and revisits stored team waits. Practice, awake and dedicated relay tasks are excluded from this scan. |
| Listener supervisor | Restarts a stopped listener with backoff from 5 to 60 seconds while the web process is running. |
| Delivery records | Reserve a send before attempting delivery. An uncertain send is held for manual reconciliation to reduce duplicates. |

A sleeping host cannot receive live updates or run recovery polls. History scans are bounded, so keep the service running throughout the question window.

## Troubleshooting

| Symptom or log entry | What to check |
| --- | --- |
| `Telegram session expired` | Recreate the session locally and update the deployed secret. |
| `Relay disabled` | Verify the group ID, exact display name, both peer IDs and optional cutoff. |
| `Relay waiting for fragments: [2]` | Find the second share in the group. Compare its message ID with `Relay skipped group message` and check the sender and format. |
| `waiting: teammates` | Check that both peers used the same task key and posted after the private question arrived. |
| `review: unfamiliar action, format or deadline` | Inspect the original question for missing instructions, unsupported controls or an expired deadline. |
| `review: validation failed` | Inspect the task manually. The candidate failed format or model verification. |
| `Relay delivery uncertain` or `previous send: unknown` | Check Telegram before retrying. The original message may already have been delivered. |
| HTTP 200 but no submissions | Check the live flags, credentials, provider errors and course feedback. A running listener alone cannot confirm delivery. |

## Tests

Run the offline regression suites after installing dependencies.

~~~bash
python -m unittest -v test_relay test_routing
~~~

They use simulated Telegram messages, model responses and temporary databases. Coverage includes conversational fragment parsing, ordering, wrong senders, conflicting contributions, deadlines, duplicate prevention, team recovery, structured answers and listener restarts.

**Avoid unrestricted test discovery for an offline run.** [test_agent.py](test_agent.py) invokes the real solver when imported and may consume provider or sandbox credits.

## Code map

| File | Responsibility |
| --- | --- |
| [app/main.py](app/main.py) | FastAPI lifecycle, readiness endpoint and listener supervision |
| [app/telegram_client.py](app/telegram_client.py) | Telegram authentication, event routing, rate limits and recovery loops |
| [app/relay.py](app/relay.py) | Dedicated three-person relay parser, round state and delivery checks |
| [app/routing.py](app/routing.py) | Adaptive classification, validation, persistent waits and receipts |
| [app/team.py](app/team.py) | Scoped group reads and explicit puzzle-value sharing |
| [app/agent.py](app/agent.py) | Model reasoning and tool-call loop |
| [app/llm.py](app/llm.py) | AI provider configuration and fallback |
| [app/tools.py](app/tools.py) | E2B Python execution |
| [app/verifier.py](app/verifier.py) | Separate model review of adaptive answers |
| [scripts/](scripts/) | Local session setup, group discovery and teammate lookup |
