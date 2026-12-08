"""One traffic identifier per running desktop app, shared by its API clients."""
from uuid import uuid4

DESKTOP_HEADERS = {"X-ShotBox-Client": "desktop", "X-ShotBox-Instance": uuid4().hex}
