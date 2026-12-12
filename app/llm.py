
import os
from openai import (
    AsyncOpenAI,
    APIConnectionError,
    APIStatusError,
    APITimeoutError
)


def providers():
    out = []

    if os.getenv("AIPIPE_TOKEN"):
        out.append((
            AsyncOpenAI(
                api_key=os.environ["AIPIPE_TOKEN"],
                base_url="https://aipipe.org/openrouter/v1",
                timeout=60,
                max_retries=0
            ),
            os.getenv("AIPIPE_MODEL", "openai/gpt-4.1-mini"),
            "AI Pipe"
        ))

    if os.getenv("GEMINI_API_KEY"):
        out.append((
            AsyncOpenAI(
                api_key=os.environ["GEMINI_API_KEY"],
                base_url=(
                    "https://generativelanguage.googleapis.com"
                    "/v1beta/openai/"
                ),
                timeout=30,
                max_retries=0
            ),
            os.environ["GEMINI_MODEL"],
            "Gemini"
        ))

    return out


async def complete(messages, tools=None):

    configured = providers()

    if not configured:
        raise RuntimeError("No API keys configured")

    for client, model, name in configured:

        try:
            print(f"Trying {name}: {model}", flush=True)

            args = {
                "model": model,
                "messages": messages
            }

            if tools:
                args["tools"] = tools

            response = await client.chat.completions.create(
                **args
            )

            print(f"{name} responded successfully", flush=True)

            return response.choices[0].message

        except APIStatusError as e:
            print(
                f"{name} failed: HTTP {e.status_code}",
                flush=True
            )

        except (APIConnectionError, APITimeoutError) as e:
            print(
                f"{name} failed: {type(e).__name__}",
                flush=True
            )

        finally:
            await client.close()

    raise RuntimeError("All AI providers failed")
