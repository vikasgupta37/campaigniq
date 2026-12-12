import asyncio
import json
import os
import time

from dotenv import load_dotenv
from evidence import CODE
from openai import AsyncOpenAI, InternalServerError, RateLimitError


class Provider:
    """One shared spend ledger. Reserve a conservative upper bound before each request."""

    def __init__(self, history):
        load_dotenv(CODE / ".env")
        self.models = {
            k: os.getenv("OPENAI_" + k.upper() + "_MODEL")
            for k in ["reasoning", "vision", "evaluator"]
        }
        self.prices = json.loads(os.getenv("MODEL_PRICES_JSON") or "{}")
        self.source = os.getenv("PRICE_SOURCE")
        self.max_cost = float(os.getenv("MAX_RUN_COST_USD") or 0)
        if (
            not os.getenv("OPENAI_API_KEY")
            or not all(self.models.values())
            or not self.source
            or not 0 < self.max_cost < 1e9
        ):
            raise ValueError(
                "Set key, models, pricing source and approved cost cap in code/.env"
            )
        for model in self.models.values():
            inp, cached, out = self.prices[model]
            if not (0 <= cached <= inp < 1e6 and 0 < inp and 0 < out < 1e6):
                raise ValueError("Invalid token prices")
        self.client = AsyncOpenAI(
            max_retries=0, timeout=float(os.getenv("REQUEST_TIMEOUT_SECONDS", "120"))
        )
        self.spent = sum(x.get("reservation", x["cost"]) for x in history)
        self.reserved = 0.0
        self.lock = asyncio.Condition()

    async def check(self):
        for model in set(self.models.values()):
            await self.client.models.retrieve(model)

    async def call(self, trace, role, **kwargs):
        model = self.models[role]
        inp, cached, out = self.prices[model]
        size = len(json.dumps(kwargs, default=str).encode())
        # Serialized base64 also bounds resized image token consumption.
        reserve = ((size + 8192) * inp + 4096 * out) / 1e6
        async with self.lock:
            while self.spent + self.reserved + reserve > self.max_cost:
                if self.reserved < 1e-10 or self.spent + reserve > self.max_cost:
                    raise RuntimeError("API budget exhausted or insufficient headroom")
                await self.lock.wait()
            self.reserved += reserve
        started = time.monotonic()
        cost = reserve
        try:
            for attempt in range(4):
                try:
                    response = await self.client.responses.create(
                        model=model, store=False, max_output_tokens=4096, **kwargs
                    )
                    break
                except (RateLimitError, InternalServerError):
                    if attempt == 3:
                        raise
                    await asyncio.sleep(2**attempt)
            usage = response.usage
            if not usage:
                raise RuntimeError("missing provider usage")
            hit = getattr(usage.input_tokens_details, "cached_tokens", 0) or 0
            cost = (
                (usage.input_tokens - hit) * inp
                + hit * cached
                + usage.output_tokens * out
            ) / 1e6
            trace["calls"].append(
                dict(
                    role=role,
                    model=model,
                    input=usage.input_tokens,
                    cached=hit,
                    output=usage.output_tokens,
                    cost=cost,
                    seconds=round(time.monotonic() - started, 3),
                    response_id=response.id,
                )
            )
            if response.status != "completed":
                raise RuntimeError("incomplete response")
            return response
        except Exception:
            if cost == reserve:
                trace["calls"].append(
                    dict(
                        role=role,
                        model=model,
                        input=0,
                        cached=0,
                        output=0,
                        cost=0,
                        missing_usage=True,
                        reservation=reserve,
                        seconds=round(time.monotonic() - started, 3),
                    )
                )
            raise
        finally:
            async with self.lock:
                self.reserved = max(0, self.reserved - reserve)
                self.spent += cost
                self.lock.notify_all()
