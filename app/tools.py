
import asyncio
from e2b_code_interpreter import Sandbox


def _run_python(code):

    if len(code) > 16000:
        return "Code exceeds size limit."

    sandbox = Sandbox.create(
        timeout=90,
        allow_internet_access=False
    )

    try:
        result = sandbox.run_code(
            code,
            timeout=30
        )

        output = "\n".join(
            result.logs.stdout + result.logs.stderr
        )

        if result.error:
            output += "\n" + str(result.error)

        return output[:12000] or "No output. Use print()."

    finally:
        sandbox.kill()


async def run_python(code):
    return await asyncio.to_thread(
        _run_python, code
    )
