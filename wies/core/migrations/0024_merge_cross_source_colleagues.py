import logging
from collections import defaultdict

from django.db import migrations, transaction
from django.db.models import Q
from django.db.models.functions import Lower

logger = logging.getLogger(__name__)


def _canonical_sort_key(colleague):
    # A linked user wins, then a Wies-sourced record, then the oldest.
    return (colleague.user_id is None, colleague.source != "wies", colleague.id)


def _repoint_contract_periods(canonical, duplicate, contract_period_model):
    """Move the duplicate's contract periods over, unless one overlaps a period
    the canonical already has: then the canonical's wins and the duplicate's is
    dropped along with the duplicate, so the hours on a day stay unambiguous."""
    for period in contract_period_model.objects.filter(colleague=duplicate):
        others = contract_period_model.objects.filter(colleague=canonical)
        if period.end_date:
            others = others.filter(start_date__lte=period.end_date)
        if others.filter(Q(end_date__isnull=True) | Q(end_date__gte=period.start_date)).exists():
            logger.warning(
                "Dropping ContractPeriod id=%s of Colleague id=%s: overlaps a period of Colleague id=%s",
                period.id,
                duplicate.id,
                canonical.id,
            )
            continue
        period.colleague = canonical
        period.save(update_fields=["colleague"])


def _merge_into_canonical(canonical, duplicate, *, placement_model, assignment_model, contract_period_model):
    """
    Repoint all FK and M2M references from `duplicate` to `canonical`, then
    delete `duplicate`. Caller must wrap in a transaction.
    """
    placement_model.objects.filter(colleague=duplicate).update(colleague=canonical)
    assignment_model.objects.filter(owner=duplicate).update(owner=canonical)
    _repoint_contract_periods(canonical, duplicate, contract_period_model)

    # user is a OneToOneField, so clear the duplicate before setting it on the canonical.
    if canonical.user_id is None and duplicate.user_id is not None:
        user_id = duplicate.user_id
        duplicate.user = None
        duplicate.save(update_fields=["user"])
        canonical.user_id = user_id
        canonical.save(update_fields=["user"])

    if canonical.suborganization_id is None and duplicate.suborganization_id is not None:
        canonical.suborganization_id = duplicate.suborganization_id
        canonical.save(update_fields=["suborganization"])

    # M2M: union onto canonical, then clear the duplicate's sets before deleting it.
    for field in ("labels", "skills"):
        ids = list(getattr(duplicate, field).values_list("id", flat=True))
        if ids:
            getattr(canonical, field).add(*ids)
            getattr(duplicate, field).clear()

    duplicate.delete()


def merge_cross_source_colleagues(colleague_model, placement_model, assignment_model, contract_period_model):
    """
    Merge colleagues that share the same email (case-insensitive), whatever
    their source. Colleagues without an email are left alone: they may be
    different people.

    Returns the number of duplicates merged.
    """
    groups = defaultdict(list)
    for colleague in colleague_model.objects.annotate(email_lower=Lower("email")).order_by("id"):
        groups[colleague.email_lower].append(colleague)

    merged = 0
    min_group_size_to_merge = 2
    for email_lower, members in groups.items():
        if len(members) < min_group_size_to_merge or not email_lower:
            continue

        with transaction.atomic():
            canonical, *duplicates = sorted(members, key=_canonical_sort_key)
            for duplicate in duplicates:
                logger.info(
                    "Merging Colleague id=%s (source=%s) into id=%s (source=%s) for email=%s",
                    duplicate.id,
                    duplicate.source,
                    canonical.id,
                    canonical.source,
                    email_lower,
                )
                _merge_into_canonical(
                    canonical,
                    duplicate,
                    placement_model=placement_model,
                    assignment_model=assignment_model,
                    contract_period_model=contract_period_model,
                )
                merged += 1

    return merged


def run_merge(apps, schema_editor):
    merge_cross_source_colleagues(
        apps.get_model("core", "Colleague"),
        apps.get_model("core", "Placement"),
        apps.get_model("core", "Assignment"),
        apps.get_model("core", "ContractPeriod"),
    )


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0023_accessrequest"),
    ]

    operations = [
        migrations.RunPython(run_merge, migrations.RunPython.noop),
    ]
