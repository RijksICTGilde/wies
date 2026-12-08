"""Removes the Wies placements of OTYS-managed colleagues before the OTYS import."""

from django.core.management.base import BaseCommand, CommandError

from wies.core.errors import SuborganizationNotFoundError
from wies.core.services.assignments import OTYS_SUBORGANIZATIONS, remove_suborganization_placements


class Command(BaseCommand):
    help = (
        "Remove the Wies placements of colleagues in the given onderdelen, plus the roles and "
        "opdrachten left empty. Shows what would go; pass --apply to delete."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--suborganization",
            action="append",
            dest="suborganizations",
            help=f"Onderdeel name, repeatable (default: {', '.join(OTYS_SUBORGANIZATIONS)})",
        )
        parser.add_argument("--apply", action="store_true", help="Delete; without it nothing changes")

    def handle(self, *args, **options):
        names = options["suborganizations"] or OTYS_SUBORGANIZATIONS
        try:
            cleanup = remove_suborganization_placements(names, apply=options["apply"])
        except SuborganizationNotFoundError as exc:
            raise CommandError(str(exc)) from exc

        for cleared in cleanup.assignments:
            suffix = " (opdracht verwijderd)" if cleared.deleted else ""
            self.stdout.write(f"{cleared.name}{suffix}: {', '.join(cleared.colleagues)}")
        verb = "Verwijderd" if options["apply"] else "Zou verwijderen"
        self.stdout.write(
            f"{verb}: {cleanup.placements_deleted} plaatsingen, {cleanup.services_deleted} rollen "
            f"en {cleanup.assignments_deleted} opdrachten."
        )
        if not options["apply"]:
            self.stdout.write(
                self.style.WARNING("Proefrun: er is niets verwijderd. Gebruik --apply om te verwijderen.")
            )
