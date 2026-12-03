from datetime import datetime, timezone
from .contracts import Decision, Selection
from .gateway import Gateway


def register_tools(registry, gateway=None):
    from p8.runtime import Tool

    backend = gateway or Gateway.configured()

    def choose(ctx, request):
        if isinstance(backend, Gateway) and getattr(ctx, "deadline", None) is not None:
            timeout = (ctx.deadline - datetime.now(timezone.utc)).total_seconds()
            return backend.choose(request, timeout=timeout, check_active=ctx.check_active)
        return backend.choose(request)

    registry.register(Tool("model.choose", Decision, Selection, choose, "model.choose", effect="read"))
