"""The request-time public Product Commerce policy."""

import logging
from dataclasses import dataclass
from enum import Enum, auto

from catalog import capabilities
from organizations.installation import InstallationUninitialized, get_primary_organization
from organizations.models import Organization

logger = logging.getLogger(__name__)


class StorefrontState(Enum):
    UNAVAILABLE = auto()
    INACTIVE = auto()
    HIDDEN = auto()
    ELIGIBLE = auto()


@dataclass(frozen=True)
class StorefrontEligibility:
    state: StorefrontState
    organization_id: int | None = None


def resolve_public_organization():
    try:
        organization = get_primary_organization()
    except InstallationUninitialized:
        logger.warning("Installation configuration is uninitialized.")
        return None
    return organization


def evaluate_storefront() -> StorefrontEligibility:
    organization = resolve_public_organization()
    if organization is None:
        return StorefrontEligibility(StorefrontState.UNAVAILABLE)
    return evaluate_product_commerce(organization)


def evaluate_product_commerce(organization: Organization) -> StorefrontEligibility:
    if organization.status != Organization.STATUS_ACTIVE:
        return StorefrontEligibility(StorefrontState.INACTIVE)
    if capabilities.PRODUCT_COMMERCE.installed:
        state = capabilities.get_product_commerce_state(organization.pk)
        if state.is_enabled and state.is_publicly_shown:
            return StorefrontEligibility(StorefrontState.ELIGIBLE, organization.pk)
    return StorefrontEligibility(StorefrontState.HIDDEN)
