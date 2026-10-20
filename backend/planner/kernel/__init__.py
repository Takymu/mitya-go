"""Контракты базы на плагинах: записи, словарь, манифест и API плагина."""

from pydantic import ConfigDict

CONTRACT_VERSION = "1.1"
KERNEL = "kernel"
FROZEN = ConfigDict(frozen=True, extra="forbid")
