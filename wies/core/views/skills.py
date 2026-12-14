"""Opdrachtrollen (``Skill``) on Beheer: add, rename, merge, delete.

Only the Applicatiebeheerder keeps them. Business Managers add roles on the fly
when they fill a team; this is where those are tidied up.
"""

from django.contrib import messages
from django.core.paginator import Paginator
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.views.decorators.http import require_http_methods

from wies.core.forms import SkillNameForm, SkillReplaceForm
from wies.core.models import Skill
from wies.core.roles import staff_required
from wies.core.services.skills import annotate_skill_usage, merge_skill, rename_skill, skill_is_locked, usage_text
from wies.core.services.urls import PAGE_PARAM, rebuild_url

from ._common import count_label, hx_redirect

MODAL_ID = "skillFormModal"


SKILLS_PER_PAGE = 60


@staff_required
def skill_admin(request):
    """The list, a page at a time with "Meer tonen", and searched on the server:
    the usage counts join every service, so the roles are never all rendered at once.

    htmx asks for the next page (``pagina``) or for a new search (``zoek``)."""
    search = request.GET.get("zoek", "").strip()
    # order_by explicitly: a query with Count annotations ignores Meta.ordering.
    skills = annotate_skill_usage(Skill.objects.filter(name__icontains=search)).order_by("name")
    page = Paginator(skills, SKILLS_PER_PAGE).get_page(request.GET.get(PAGE_PARAM))
    rows = list(page.object_list)
    for skill in rows:
        skill.usage_text = usage_text(skill)
    context = {
        "skills": rows,
        "search": search,
        "search_status": (
            count_label(page.paginator.count, "opdrachtrol gevonden", "opdrachtrollen gevonden") if search else ""
        ),
        "next_page_url": (
            rebuild_url("", request.GET, **{PAGE_PARAM: page.next_page_number()}) if page.has_next() else None
        ),
    }
    if "HX-Request" not in request.headers:
        return render(request, "skill_admin.html", context)
    if request.GET.get(PAGE_PARAM):
        return render(request, "parts/skill_rows.html", context)
    return render(request, "parts/skill_results.html", context)


def _render_sheet(request, form, *, title, button_label, post_url, intro="", destructive=False):
    # generic_form_modal sends only the body back after a POST, so a validation
    # error refreshes the open sheet instead of stacking a second one on it.
    return render(
        request,
        "parts/generic_form_modal.html",
        {
            "content": form,
            "modal_title": title,
            "intro": intro,
            "form_button_label": button_label,
            "button_appearance": "destructive" if destructive else "primary",
            "form_post_url": post_url,
            "modal_element_id": MODAL_ID,
        },
    )


def _locked_response(request, skill):
    """The refusal for a role on an opdracht from OTYS, as a dialog. A POST
    retargets it to the modal slot, or it would land inside the open form."""
    response = render(
        request,
        "parts/info_modal.html",
        {
            "dialog_text": "Rol niet aan te passen",
            "dialog_supporting": (
                f"'{skill.name}' staat op opdrachten uit OTYS. Die rollen beheer je in OTYS, "
                "dus je kunt deze rol hier niet wijzigen, samenvoegen of verwijderen."
            ),
        },
    )
    if request.method == "POST":
        response["HX-Retarget"] = f"#{MODAL_ID}"
        response["HX-Reswap"] = "innerHTML"
    return response


@staff_required
@require_http_methods(["GET", "POST"])
def skill_create(request):
    if request.method == "POST":
        form = SkillNameForm(request.POST)
        if form.is_valid():
            skill = form.save()
            messages.success(request, f'Rol "{skill.name}" is toegevoegd.')
            return hx_redirect(reverse("skill-admin"))
    else:
        form = SkillNameForm()
        form.fields["name"].widget.attrs["autofocus"] = True
    return _render_sheet(
        request, form, title="Rol toevoegen", button_label="Voeg rol toe", post_url=reverse("skill-create")
    )


@staff_required
@require_http_methods(["GET", "POST"])
def skill_rename(request, public_id):
    skill = get_object_or_404(Skill, public_id=public_id)
    if skill_is_locked(skill):
        return _locked_response(request, skill)
    old_name = skill.name
    if request.method == "POST":
        form = SkillNameForm(request.POST, instance=skill)
        if form.is_valid():
            skill = rename_skill(form, request)
            messages.success(request, f'Rol "{old_name}" heet nu "{skill.name}".')
            return hx_redirect(reverse("skill-admin"))
    else:
        form = SkillNameForm(instance=skill)
        form.fields["name"].widget.attrs["autofocus"] = True
    return _render_sheet(
        request,
        form,
        title="Rol wijzigen",
        button_label="Opslaan",
        post_url=reverse("skill-rename", kwargs={"public_id": public_id}),
    )


def _replace_sheet(request, source, *, done_text, field_label=None, **sheet):
    """Merging and deleting a role in use are the same act: every use of
    ``source`` moves to the role picked here, and ``source`` goes. The success
    message is ``done_text`` followed by the picked role."""
    if request.method == "POST":
        form = SkillReplaceForm(request.POST, source=source, label=field_label)
        if form.is_valid():
            target = form.cleaned_data["target"]
            merge_skill(source, target, request)
            messages.success(request, f'{done_text} "{target.name}".')
            return hx_redirect(reverse("skill-admin"))
    else:
        form = SkillReplaceForm(source=source, label=field_label)
    return _render_sheet(request, form, **sheet)


@staff_required
@require_http_methods(["GET", "POST"])
def skill_merge(request, public_id):
    source = get_object_or_404(Skill, public_id=public_id)
    if skill_is_locked(source):
        return _locked_response(request, source)
    return _replace_sheet(
        request,
        source,
        done_text=f'Rol "{source.name}" is samengevoegd met',
        field_label="Samenvoegen met",
        title=f"{source.name} samenvoegen",
        intro=(
            f"Alle plaatsingen en aanvragen met de rol '{source.name}' krijgen de rol die je kiest, "
            f"ook afgelopen plaatsingen. Daarna verdwijnt '{source.name}'."
        ),
        button_label="Voeg rollen samen",
        post_url=reverse("skill-merge", kwargs={"public_id": public_id}),
    )


@staff_required
@require_http_methods(["GET", "POST"])
def skill_delete(request, public_id):
    """An unused role goes after a confirmation; a role in use needs another
    role to take its place, so no plaatsing or aanvraag is left without one."""
    skill = get_object_or_404(annotate_skill_usage(Skill.objects.all()), public_id=public_id)
    if skill.is_locked:
        return _locked_response(request, skill)
    post_url = reverse("skill-delete", kwargs={"public_id": public_id})

    if skill.service_count:
        usage = usage_text(skill)
        return _replace_sheet(
            request,
            skill,
            done_text=f'Rol "{skill.name}" is verwijderd en vervangen door',
            title=f"{skill.name} verwijderen",
            intro=(
                f'De rol "{skill.name}" wordt nog gebruikt: {usage[0].lower()}{usage[1:]}. '
                "Kies de rol die daarvoor in de plaats komt."
            ),
            button_label="Vervang en verwijder rol",
            post_url=post_url,
            destructive=True,
        )

    if request.method == "POST":
        skill.delete()
        messages.success(request, f'Rol "{skill.name}" is verwijderd.')
        return hx_redirect(reverse("skill-admin"))
    return render(
        request,
        "parts/confirm_delete_modal.html",
        {
            "dialog_text": f"Rol verwijderen: {skill.name}?",
            "dialog_supporting": "Deze rol wordt nergens gebruikt.",
            "confirm_label": "Verwijder rol",
            "cancel_label": "Behoud rol",
            "form_post_url": post_url,
        },
    )
