from .contracts import Decision, Selection
from .gateway import Gateway


def register_tools(registry, gateway=None):
    from p8.runtime import Tool

    backend = gateway or Gateway.configured()

    def choose(ctx, request):
        return backend.choose(request)

    registry.register(Tool("model.choose", Decision, Selection, choose, "model.choose", effect="read"))
