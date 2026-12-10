"""Saving a list of editable specs with the same audit events as inline edit.

Shared by the child-sheet panels (placement, assignment), the onboarding flow and
the opdracht CSV import, so saving outside the HTMX inline-edit route audits identically.
"""

from __future__ import annotations

from wies.core.inline_edit.audit import emit_inline_edit_audit_event
from wies.core.inline_edit.base import EditableGroup
from wies.core.inline_edit.forms import current_value, resolve_editables, save_spec


def save_edit_specs(request, specs, cleaned_data, *, user=None) -> bool:
    """Saves the specs whose value changed, with the same audit events as inline edit.

    A spec whose incoming value equals what is stored is skipped: nothing written,
    no event. Forms submit every field, so an untouched one must not cost a save.

    Opens no transaction of its own: the caller sets the boundary, so a panel can
    add its own follow-up work inside the same transaction.

    ``user`` is who the events name; it defaults to ``request.user``, so a caller
    without a request (the CSV import) can pass ``request=None``.

    Returns True if any spec's value actually changed — the inline-edit view uses
    this to decide whether to announce a save (onboarding submits every field, so
    an untouched one must not report "opgeslagen").
    """
    user = user or request.user
    changed = False
    for editable_set, spec, obj in specs:
        spec_editables = resolve_editables(editable_set, spec)
        if isinstance(spec, EditableGroup):
            before = {e.name: current_value(obj, e) for e in spec_editables}
            incoming = {e.name: cleaned_data.get(e.field or e.name) for e in spec_editables}
        else:
            before = current_value(obj, spec)
            incoming = cleaned_data.get(spec.field or spec.name)
        if before == incoming:
            continue
        save_spec(spec, spec_editables, cleaned_data, obj)
        if isinstance(spec, EditableGroup):
            after = {e.name: current_value(obj, e) for e in spec_editables}
        else:
            after = current_value(obj, spec)
        changed = changed or (before != after)
        emit_inline_edit_audit_event(
            editable_set,
            spec,
            obj,
            before,
            after,
            user,
            child_editables=spec_editables if isinstance(spec, EditableGroup) else None,
            request=request,
        )
    return changed
