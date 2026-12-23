"""Compatibility shim: the ownership contract now lives in ``harbor.sandbox.ownership.base``."""

from harbor.sandbox.ownership.base import OwnershipBackendError as OwnershipBackendError
from harbor.sandbox.ownership.base import RenewOutcome as RenewOutcome
from harbor.sandbox.ownership.base import SandboxOwnershipStore as SandboxOwnershipStore

__all__ = [
    "OwnershipBackendError",
    "RenewOutcome",
    "SandboxOwnershipStore",
]
