"""Authorization rules for Automizer's multi-device hierarchy.

The hierarchy is a server-enforced trust model, not a UI visibility setting.
Current tiers are deliberately limited to controller and node. The numeric
ordering reserves room for intermediate tiers without enabling them early.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import FrozenSet


NODE = 0
CONTROLLER = 100
SUPPORTED_TIERS = frozenset({NODE, CONTROLLER})

DEVICE_CONTROL = "device.control"
STORAGE_READ = "storage.read"
STORAGE_WRITE = "storage.write"
STORAGE_SYNC = "storage.sync"
ADB_SHELL = "adb.shell"


class HierarchyError(ValueError):
    """A device identity or tier is invalid for the current protocol."""


@dataclass(frozen=True)
class DeviceIdentity:
    device_id: str
    platform: str
    tier: int

    def __post_init__(self) -> None:
        if not isinstance(self.device_id, str) or not self.device_id.strip() or len(self.device_id) > 128:
            raise HierarchyError("Device ID must contain 1 to 128 characters.")
        if self.platform not in {"pc", "android"}:
            raise HierarchyError("Device platform must be pc or android.")
        if isinstance(self.tier, bool) or self.tier not in SUPPORTED_TIERS:
            raise HierarchyError("Only controller and node tiers are enabled in this version.")


def authorize(
    actor: DeviceIdentity,
    target: DeviceIdentity,
    capability: str,
    *,
    target_grants: FrozenSet[str] = frozenset(),
    mutual_controller_link: bool = False,
    peer_grants: FrozenSet[str] = frozenset(),
) -> bool:
    """Return whether actor may use `capability` against target.

    `target_grants` are capabilities the target owner granted to this higher-tier
    controller. A controller-to-controller relationship is usable only after
    both controllers accepted it; `peer_grants` is the agreed capability set.
    Nodes never gain authority from sharing a tier with another node.
    """
    if actor.device_id == target.device_id:
        return False
    if not isinstance(capability, str) or not capability:
        return False

    if actor.tier > target.tier:
        return capability in target_grants

    if (
        actor.tier == CONTROLLER
        and target.tier == CONTROLLER
        and mutual_controller_link
    ):
        return capability in peer_grants

    # Equal-tier nodes and every lower-to-higher request are denied.
    return False


def may_control(
    actor: DeviceIdentity,
    target: DeviceIdentity,
    *,
    target_grants: FrozenSet[str] = frozenset(),
    mutual_controller_link: bool = False,
    peer_grants: FrozenSet[str] = frozenset(),
) -> bool:
    return authorize(
        actor, target, DEVICE_CONTROL,
        target_grants=target_grants,
        mutual_controller_link=mutual_controller_link,
        peer_grants=peer_grants,
    )


def may_read_storage(
    actor: DeviceIdentity,
    target: DeviceIdentity,
    *,
    target_grants: FrozenSet[str] = frozenset(),
    mutual_controller_link: bool = False,
    peer_grants: FrozenSet[str] = frozenset(),
) -> bool:
    return authorize(
        actor, target, STORAGE_READ,
        target_grants=target_grants,
        mutual_controller_link=mutual_controller_link,
        peer_grants=peer_grants,
    )


def may_write_storage(
    actor: DeviceIdentity,
    target: DeviceIdentity,
    *,
    target_grants: FrozenSet[str] = frozenset(),
    mutual_controller_link: bool = False,
    peer_grants: FrozenSet[str] = frozenset(),
) -> bool:
    return authorize(
        actor, target, STORAGE_WRITE,
        target_grants=target_grants,
        mutual_controller_link=mutual_controller_link,
        peer_grants=peer_grants,
    )


def may_run_adb_shell(
    actor: DeviceIdentity,
    target: DeviceIdentity,
    *,
    target_grants: FrozenSet[str] = frozenset(),
    mutual_controller_link: bool = False,
    peer_grants: FrozenSet[str] = frozenset(),
) -> bool:
    """Check the separately granted ADB shell capability for a target device."""
    return authorize(
        actor, target, ADB_SHELL,
        target_grants=target_grants,
        mutual_controller_link=mutual_controller_link,
        peer_grants=peer_grants,
    )
