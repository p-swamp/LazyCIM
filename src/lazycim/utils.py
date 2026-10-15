"""Helpers shared by the backends."""

import inspect

from loguru import logger


def not_implemented() -> None:
    """Log and raise ``NotImplementedError`` for the method that called this."""
    frame = inspect.currentframe().f_back
    method_name = frame.f_code.co_name

    self_obj = frame.f_locals.get("self")
    class_name = type(self_obj).__name__ if self_obj else "<unknown>"

    msg = f"{class_name}.{method_name}() is not implemented"

    logger.error(msg)
    raise NotImplementedError(msg)
