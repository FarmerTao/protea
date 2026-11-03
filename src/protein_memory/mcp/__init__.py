"""MCP package initialization."""

__all__ = ["app", "main"]


def __getattr__(name):
    # Keep optional MCP imports lazy and avoid executing server twice under -m.
    if name in __all__:
        from . import server

        return getattr(server, name)
    raise AttributeError(name)
