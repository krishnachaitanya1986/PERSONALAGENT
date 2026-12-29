import os
import secrets

from fastapi.testclient import TestClient

from api import app

os.environ.pop("OPENROUTER_API_KEY", None)
os.environ.pop("CHITTI_ENABLE_DESKTOP", None)
key = secrets.token_hex(32)
os.environ["CHITTI_TOKEN"] = key
with TestClient(app) as c:
    assert c.get("/state").status_code == 401
    c.headers["Authorization"] = "Bearer " + key
    for command, expected in [("add Python", {"Python": False}), ("delete Python", {})]:
        review = c.post("/chat", json={"prompt": command}).json()
        decision = {"id": review["id"], "approve": True}
        assert c.post("/decision", json=decision).json()["items"] == expected
        assert c.post("/decision", json=decision).status_code == 409
print("API OK")
