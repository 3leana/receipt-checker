import os
import time

import anthropic
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

load_dotenv()

MODEL = "claude-haiku-5-5"

# Price in dollars per million tokens. Check the pricing page and update if it has changed.
PRICE_IN_PER_MTOK = 0.10
PRICE_OUT_PER_MTOK = 0.50

MAX_INPUT_CHARS = 4000
MAX_OUTPUT_TOKENS = 500

# The key is read from the environment on the server. It never reaches the browser.
client = anthropic.Anthropic(api_key=os.environ.get("ANTHROPIC_API_KEY", "missing"))

app = FastAPI()


class RunRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=MAX_INPUT_CHARS)


def cost_in_dollars(input_tokens: int, output_tokens: int) -> float:
    return (
        input_tokens / 1_000_000 * PRICE_IN_PER_MTOK
        + output_tokens / 1_000_000 * PRICE_OUT_PER_MTOK
    )


@app.post("/api/run")
def run(req: RunRequest):
    start = time.perf_counter()
    try:
        response = client.messages.create(
            model=MODEL,
            max_tokens=MAX_OUTPUT_TOKENS,
            messages=[{"role": "user", "content": req.text}],
        )
    except anthropic.APIError as e:
        raise HTTPException(status_code=502, detail=f"Model call failed: {e}")
    seconds = time.perf_counter() - start

    reply = "".join(b.text for b in response.content if b.type == "text")
    input_tokens = response.usage.input_tokens
    output_tokens = response.usage.output_tokens

    return {
        "reply": reply,
        "model": MODEL,
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "cost_dollars": cost_in_dollars(input_tokens, output_tokens),
        "seconds": round(seconds, 3),
    }


# Keep this last so the API route above is matched first.
app.mount("/", StaticFiles(directory="static", html=True), name="static")