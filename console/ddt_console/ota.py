"""Flash an ESPHome device over the air with ESPHome's own uploader.

The uploader is ESPHome's espota2, pinned to the version the firmware here is
built with, so the protocol (authentication, compression, encryption, retries)
is the one the devices speak. Its log lines go to the job's log.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from pathlib import Path


class FlashError(RuntimeError):
    pass


class _ToJob(logging.Handler):
    def __init__(self, say: Callable[[str], None]) -> None:
        super().__init__(logging.INFO)
        self.say = say

    def emit(self, record: logging.LogRecord) -> None:
        try:
            self.say(record.getMessage())
        except Exception:  # a log line must never break the upload
            pass


def flash(address: str, port: int, password: str | None, image: Path, noise_psk: str | None = None,
          log: Callable[[str], None] = lambda _: None) -> None:
    try:
        from esphome import espota2
    except ImportError as err:  # the console image always has it; a bare test run may not
        raise FlashError("ESPHome is not installed in the console") from err
    handler = _ToJob(log)
    logger = logging.getLogger("esphome")
    logger.addHandler(handler)
    old_level = logger.level
    logger.setLevel(logging.INFO)
    try:
        code, _host = espota2.run_ota(address, port, password, image, noise_psk=noise_psk)
    finally:
        logger.removeHandler(handler)
        logger.setLevel(old_level)
    if code != 0:
        raise FlashError("the upload did not finish; the lines above say why")
