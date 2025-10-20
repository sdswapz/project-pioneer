"""
Monthly PII budget enforcement utilities.

Tracks the number of PII-labelled fields stored per tenant and prevents
overages beyond the configured monthly allowance.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Mapping, Sequence, Tuple

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from ingestion.models import PIIBudgetTracker

# Canonical keys considered PII when present in finding.location or metadata.
PII_FIELDS = {
    "email",
    "emails",
    "username",
    "user_name",
    "full_name",
    "first_name",
    "last_name",
    "phone",
    "phone_number",
    "ip_address",
    "ip",
    "ssn",
    "national_id",
    "passport",
    "credit_card",
    "card_number",
    "account_id",
    "device_id",
    "address",
}


class PIIBudgetExceeded(Exception):
    """Raised when a tenant exhausts their monthly PII budget."""

    def __init__(self, current: int, limit: int):
        super().__init__("PII_BUDGET_EXCEEDED")
        self.current = current
        self.limit = limit


@dataclass
class PIIBudgetResult:
    allowed: bool
    consumed_this_request: int
    total_for_month: int
    limit: int


def enforce_pii_budget(tenant_id, records: Sequence[Mapping]) -> PIIBudgetResult:
    """
    Increment the tenant's monthly PII usage counter and raise if over budget.

    Args:
        tenant_id: UUID (str or UUID object)
        records: Sequence of Core Record payloads being ingested

    Returns:
        PIIBudgetResult

    Raises:
        PIIBudgetExceeded: when the new total would surpass the tenant's limit.
    """

    pii_count = sum(_count_pii_fields(record) for record in records)
    if pii_count == 0:
        return PIIBudgetResult(True, 0, 0, _get_default_limit())

    current_month = timezone.now().date().replace(day=1)
    limit_default = _get_default_limit()

    with transaction.atomic():
        tracker, created = (
            PIIBudgetTracker.objects.select_for_update()
            .get_or_create(
                tenant_id=tenant_id,
                month=current_month,
                defaults={"pii_field_count": 0, "monthly_limit": limit_default},
            )
        )

        if created and tracker.monthly_limit != limit_default:
            tracker.monthly_limit = limit_default

        limit = tracker.monthly_limit or limit_default
        new_total = tracker.pii_field_count + pii_count

        if new_total > limit:
            raise PIIBudgetExceeded(current=tracker.pii_field_count, limit=limit)

        tracker.pii_field_count = new_total
        tracker.monthly_limit = limit
        tracker.save(update_fields=["pii_field_count", "monthly_limit", "updated_at"])

    return PIIBudgetResult(True, pii_count, new_total, limit)


def _count_pii_fields(record: Mapping) -> int:
    finding = record.get("finding", {}) if isinstance(record, Mapping) else {}
    location = finding.get("location", {})
    metadata = finding.get("metadata", {})
    pii_fields = finding.get("pii_fields", [])

    count = _count_matching_keys(location)
    count += _count_matching_keys(metadata)

    if isinstance(pii_fields, Iterable):
        count += len([field for field in pii_fields if str(field).lower() in PII_FIELDS])

    return count


def _count_matching_keys(container: Mapping) -> int:
    if not isinstance(container, Mapping):
        return 0
    return sum(1 for key, value in container.items() if value and str(key).lower() in PII_FIELDS)


def _get_default_limit() -> int:
    return getattr(settings, "DEFAULT_PII_BUDGET", 100_000)
