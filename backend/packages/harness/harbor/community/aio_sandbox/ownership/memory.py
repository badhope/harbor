"""Compatibility shim: the memory ownership store now lives in ``harbor.sandbox.ownership.memory``."""

from harbor.sandbox.ownership.base import RenewOutcome as RenewOutcome
from harbor.sandbox.ownership.base import SandboxOwnershipStore as SandboxOwnershipStore
from harbor.sandbox.ownership.memory import MemoryOwnershipStore as MemoryOwnershipStore

__all__ = [
    "MemoryOwnershipStore",
    "RenewOutcome",
    "SandboxOwnershipStore",
]
