"""Optional, single-owner Python HTTP backend. Run one worker."""

import os
import secrets
from threading import Lock

from fastapi import Depends, FastAPI, HTTPException, Request
from pydantic import BaseModel, Field, StrictBool

from core import Assistant
from desktop import DesktopExecutor
from settings import configuration, desktop_enabled


def authenticate(request: Request):
    key = os.environ.get("CHITTI_TOKEN", "")
    if len(key) < 32 or not secrets.compare_digest(
        request.headers.get("authorization", "").encode(), ("Bearer " + key).encode()
    ):
        raise HTTPException(401)


app = FastAPI(dependencies=[Depends(authenticate)])
lock = Lock()
items = {}
history = []
pending = {}


class Message(BaseModel):
    prompt: str = Field(min_length=1, max_length=4000)


class Decision(BaseModel):
    id: str
    approve: StrictBool


def finish(result):
    items.clear()
    items.update(result["items"])
    if result["agent"] != "desktop":
        history.append(("assistant", result["reply"]))
    del history[:-8]
    return result


@app.post("/chat")
def chat(body: Message):
    with lock:
        if pending:
            raise HTTPException(409, "Review pending action first")
        client, model = configuration()
        flow = Assistant(client, model, DesktopExecutor(desktop_enabled()))
        result = flow.run(
            {"prompt": body.prompt, "items": items.copy(), "history": history.copy()}
        )
        history.append(("user", body.prompt))
        if result.get("__interrupt__"):
            review = result["__interrupt__"][0]
            pending[review.id] = flow
            return {"id": review.id, "review": review.value}
        return finish(result)


@app.post("/decision")
def decide(body: Decision):
    with lock:
        if body.id not in pending:
            raise HTTPException(409)
        result = pending.pop(body.id).decide(body.approve)
        items.clear()
        return finish(result)


@app.get("/state")
def state():
    with lock:
        return {
            "items": items.copy(),
            "history": history.copy(),
            "pending": list(pending),
        }
