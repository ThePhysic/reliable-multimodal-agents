"""Verified inspection tasks for a bounded indoor mobile robot."""


def build_plan(kind, objective, parameters, mode="single"):
    from .workflow import inspection_plan

    return inspection_plan(kind, objective, parameters, mode)


def register_tools(registry):
    from .workflow import register

    register(registry)
