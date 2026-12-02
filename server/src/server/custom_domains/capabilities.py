from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

_RANGE_DETAIL = {
    "range_data_missing": "Cloudflare IP range data is missing",
    "range_data_invalid": "Cloudflare IP range data is invalid",
    "range_data_stale": "Cloudflare IP range data is stale",
}


@dataclass(frozen=True)
class DomainCapabilities:
    status: str
    detail: str | None
    control_ready: bool
    routing_ready: bool
    cloudflare_ready: bool
    cloudflare_detail: str | None
    cloudflare_warning: str | None
    cloudflare_ranges_confirmed_at: datetime | None
    automatic_ready: bool
    automatic_detail: str | None


def compute_capabilities(
    *,
    enabled: bool,
    control_configured: bool,
    ingress_ips: frozenset[str],
    control,
    diagnostician,
    range_state,
    diagnostic_runtime_ready: bool,
    coordinator,
    withdrawing: bool = False,
) -> DomainCapabilities:
    runtime_ready = bool(control and control.is_ready())
    control_ready = bool(enabled and control_configured and runtime_ready)
    routing_ready = bool(ingress_ips)

    if not enabled:
        status = "disabled"
        detail = (
            "Custom domains are disabled and their Traefik routers are being withdrawn"
            if withdrawing
            else "Custom domains are not enabled on this Buzz server"
        )
    elif not control_configured or control is None:
        status = "unready"
        detail = "Custom domains are enabled but the control plane is not configured"
    elif not runtime_ready:
        status = "unready"
        detail = "Custom domain control plane is not ready"
    elif not routing_ready:
        status = "unready"
        detail = "Custom domain production routing is not configured"
    else:
        status = "ready"
        detail = None

    # Cloudflare support is derived from runtime health, not an operator flag:
    # the full reconcile runtime must be up and the Cloudflare IP ranges valid.
    range_error = (
        diagnostician.range_error
        if diagnostician
        else range_state.error if range_state else "range_data_missing"
    )
    if not control_ready:
        cloudflare_detail = detail
    elif not diagnostic_runtime_ready:
        cloudflare_detail = "Cloudflare diagnostic runtime is not configured"
    elif range_error:
        cloudflare_detail = _RANGE_DETAIL.get(
            range_error, "Cloudflare IP range data is unavailable"
        )
    else:
        cloudflare_detail = None
    cloudflare_ready = cloudflare_detail is None
    # One read of the ranges, so a concurrent refresh cannot pair a warning
    # about the old ranges with the confirmation time of the new ones.
    ranges = range_state.ranges if range_state else None
    cloudflare_warning = ranges.expiry_warning() if cloudflare_ready and ranges else None
    cloudflare_ranges_confirmed_at = ranges.published_at if ranges else None

    # Automatic onboarding is the only path and is independent of Cloudflare:
    # a server without Cloudflare still onboards direct domains automatically.
    coordinator_ready = bool(coordinator)
    automatic_ready = bool(status == "ready" and coordinator_ready)
    if status != "ready":
        automatic_detail = detail
    elif not coordinator_ready:
        automatic_detail = "Automatic domain transition runtime is not configured"
    else:
        automatic_detail = None

    return DomainCapabilities(
        status,
        detail,
        control_ready,
        routing_ready,
        cloudflare_ready,
        cloudflare_detail,
        cloudflare_warning,
        cloudflare_ranges_confirmed_at,
        automatic_ready,
        automatic_detail,
    )
