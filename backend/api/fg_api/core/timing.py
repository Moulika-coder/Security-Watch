"""Note when each request arrived, so an upload's full duration can be measured."""

import time


class ArrivalTimeMiddleware:
    """Sets `request.state.received_at` before the request body is read."""

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] == "http":
            scope.setdefault("state", {})["received_at"] = time.perf_counter()
        await self.app(scope, receive, send)
