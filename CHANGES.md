# Changes

This files lists the changes during the lifetime of this project.

## unreleased

- 920: (migration) consultants and Business Managers can edit the name, description and Taken of opdrachten from the OTYS upload; once changed in Wies, a re-upload leaves the name or description alone. Any Business Manager can delete an OTYS opdracht, and remove OTYS team members from a Wies opdracht (both return with the next upload if still in the file). Opdrachten from OTYS show their Updates tab, and the team notes "Wordt beheerd in OTYS" and "Deels beheerd in OTYS" are gone; the lock on each OTYS row of a Wies opdracht remains

## 2026-12-17

- 923: a Wies opdracht can get team members from OTYS: the opdracht import adds rows with an "Opdracht - Wies-id" to that opdracht
- 923: "Wordt beheerd in OTYS" and "Beheerd in OTYS" on a team or aanvraag now only show to whoever would otherwise edit it (the Business Manager), and on a consultant's own row
- 921: rows of one project-id with different opdracht details (name, description, business manager, opdrachtgever 1) no longer skip the project: the first row that fills in a detail decides it, and the downloadable file marks the differing rows in a "Waarschuwing" column
- 915: upgrade NLDD design system from 0.32.1 to 0.33.0
- 924: the organizations are synced with organisaties.overheid.nl every night, no longer only by hand from the staff page
- 924: (post-release actions) a failing background task (such as the organization sync) is recorded as an error event and posted to Mattermost, like an error in the web app
- 892: (internal) PR preview deployments and their images are removed on close, also for a PR with a merge conflict, and a daily job removes any that remain
- 866: (internal) Dependabot PRs with only minor and patch updates are merged automatically once the tests pass, and then deployed; updates are grouped per ecosystem and wait a week after release, majors, NLDD and linter upgrades still need a human

## 2026-12-14

- 914: the opdracht import accepts a different start or end date per row of a project: the row's dates become the period of its plaatsing or aanvraag, and the opdracht runs from the earliest start to the latest end
- 914: an opdracht skipped for an error in the import file keeps the version of the previous upload instead of being deleted

## 2026-12-10_2

- 911: the opdracht CSV import groups rows into one opdracht by a new "Project - id" column instead of by opdracht name;
- 911: the opdracht import takes an Excel file (.xlsx) instead of a CSV; the error file, the example file and the koppeltabel opdrachtgevers are Excel files too

## 2026-12-10

- 905: Applicatiebeheerders can add, search, rename, merge and delete assignment roles (opdrachtrollen) on Beheer > Opdrachtrollen

## 2026-12-09

- 897: the times under "Recente taken" on the Database page are Dutch local time instead of UTC
- 853: (migration)(post-release actions) people without an account request access on the no-access page; Gebruikersbeheerders approve or reject them above the list on Beheer > Gebruikers. Users get an email on the decision.
- 901: upgrade NLDD design system from 0.28.0 to 0.32.1
- 894: rework the opdracht CSV import: new Dutch format as preparation for manual OTYS imports
- 894: the "Bekijk opdrachten" menu on an opdrachtgever in the opdracht panel navigates again
- 894: fix running local tests no longer triggers mattermost messages

## 2026-12-03

- 694: text editor with formatting (Markdown) for the opdracht description, "Wie we zoeken" and "Taken"
- 694: your profile updates right after a save
- 694: (accessibility) a screen reader announces the "Opdrachtgever(s)" error with the picker
- #868: Show the onderdeel on the person cards in "Wie zit waar?", on the rows in Bezetting and in the team list of an opdracht
- 885: upgrade NLDD design system from 0.27.1 to 0.28.0 (#880)
- 883: (internal) one `hx_redirect` helper in `views/_common.py` replaces twelve copies of the HX-Redirect response
- 882: a Gebruikersbeheerder can delete their own account without an error; they are logged out right away
- 881: opening a beheer or business-management page while logged out now leads to the login instead of the "Geen toegang" page
- 877: remove staging deployment from pipeline

## 2026-11-23

- 805: Wie zit waar? lists every colleague with an account, also without a current opdracht (card "Nu geen opdracht"); a Business Manager shows up with the number of opdrachten they manage, so new accounts can find themselves (#778). The onboarding says so. The empty state now says "Geen collega's gevonden" / "Geen opdrachten gevonden". A banner on Wie zit waar? (which you can dismiss) says missing opdrachten are still being added; the onboarding no longer says Wies only holds RIG and Digi Gilde opdrachten

## 2026-11-18

- 843: replace custom JavaScript with NLDD's own components; the "Probeer het inloggen opnieuw" button on the login error page works again, and the opdrachtgever picker and filter get a back button when opened from another sheet
- 842: upgrade NLDD design system from 0.21.1 to 0.25.0
- 844: (internal) split `wies/core/views.py` into a `wies/core/views/` package with one module per domain; no change in behaviour
- 851: (internal) clean up dependency directions: code outside `wies/core/views/` no longer imports from it, helpers shared across modules lose their underscore, and most function-local imports move to module level
- 854: move generic helpers to services/urls.py; improve structure urls.py; add hardening on user provided values
- 856: team member edit URLs say what they edit (`?bewerken=`/`?toevoegen=` on the panel you came from instead of `?opdracht=…&teamlid=…`); back and save from the role sheet on a colleague panel now return to that panel instead of the opdracht
- 855: (internal) remove redundant `@login_required` decorators; `LoginRequiredMiddleware` already enforces login on every view
- 858: (internal) one `resolve_side_panel` helper decides which side panel the URL opens, replacing four copies in the list, profile and bezetting views; `is_side_panel_request` is the single HX-Target check and only accepts `side-panel-content`

## 2026-11-11

- 817: upgrade NLDD design system from 0.13.2 to 0.21.1
- 744: security hardening
- 784: (migration) the source system is called "OTYS" instead of "OTYS IIR", in the opdracht panel and in the handleiding; the e-mail to an opdracht's owner says "Wies" instead of "WIES"
- 804: consultants no longer see the hours per week of their own role; only business managers do, and an open aanvraag still shows its hours to everyone
- 804: the Subgroep label category is only shown and set in Business management (Bezetting) and the user list; Wie zit waar? filters, the onboarding, the profile and the colleague panel leave it out, and a Subgroep label in an old Wie zit waar? link shows as an unknown label
- 804: Thema is no longer a default label category (setup and dummy data); the handleiding speaks of Expertise only
- 772: (migration) an aanvraag has its own "Wie we zoeken" and "Standplaats" and can start "per direct" for a duration; existing aanvragen move their old taken to "Wie we zoeken", "Taken" are left to the placed consultant
- 772: Aanvragen shows one card per open aanvraag, plus a "Nog geen aanvraag" card for an opdracht without any role, with counts, search and filters per aanvraag and a new Standplaats filter; it moved to /aanvragen/ (/opdrachten/ redirects, #607)
- 809: bump dependencies for security patches
- 815: containers pull latest debian patches
- 775: "merk" is renamed to "onderdeel" throughout the UI; the admin page moves to `/beheer/onderdelen/` and the filter parameter `merk` becomes `onderdeel`; the CSV import columns `brand`, `owner_brand` and `colleague_brand` are renamed to `suborganization`, `owner_suborganization` and `colleague_suborganization`
- 797: accessibility fixes from the loep audit: keyboard reach, text that wraps instead of being cut off, date fields that refuse text that is no date, clearer back buttons and Handleiding, and a "Sitemap" page in the footer

## 2026-11-03_2

- 808: fix deployment name staging env

## 2026-11-03

- 802: upgrade NLDD design system from 0.10.0 to 0.13.2 and drop the workarounds it makes obsolete; every form keeps novalidate
- 783: bump dependencies for security patches and change trivy interval to "daily"
- 806: more security patches
- 787: (post-release actions) `ALLOWED_EMAIL_DOMAINS` overrides which email domains may log in (comma-separated, default `@rijksoverheid.nl,@minbzk.nl`)
- 786: also release to zad staging on tag
- 798: NLDD and htmx are now npm packages (package.json + package-lock.json, kept up to date by Dependabot), copied into static/vendor at build time instead of committed

## 2026-10-28

- 780: new page Handleiding for consultants (/handleiding/), with screenshots, linked from the footer
- 767: Bezetting timeline is a list for screen readers, with each bar's period and free days as text; bar borders and the pressed status card meet WCAG contrast; status card names start with their visible text
- 767: Bezetting month axis stays visible while scrolling and the months are in Dutch; bars show the client and role, and an extension of an opdracht reads as such and no longer counts as ending soon; the colleague panel lists opdrachten in the same order as the timeline (running, planned, finished)
- 774: picking an organization from the search suggestions applies it as a filter again, instead of searching on the typed text (#728)
- 766: switching between the Persoon and Opdracht views now works with the arrow keys (a11y)
- 755: dependency updates, including a security fix
- 773: the security policy (SECURITY.md) is now readable in Wies at /beveiliging/, linked from the footer and the FAQ; the privacy page generator is renamed to `manage.py generate_docs_html` and renders both pages
- 757: Beheer › Labels: fields in "Categorieën beheren" get a name per category and visible column headers, and each "Label toevoegen" button's accessible name now starts with its visible text ("Label toevoegen aan <categorie>") (accessibility)
- 768: accessibility: the colleague panel's name is a heading, card grids are announced as lists, and the privacy chip's focus stop has a role and name
- 770: the Toegankelijkheid page states the current accessibility status (A, 19 October 2026) as text with a link to the register, replacing the outdated label image (status C)
- 769: the date filter no longer refreshes the list on every keystroke and keeps focus in the field after the refresh; the client picker in the assignment form is a named group and says at least 1 client is required (accessibility)
- 771: in sheets, the field or option with keyboard focus no longer disappears behind the sticky button at the bottom or the title bar at the top; the current page in the Beheer menu is also shown in bold, not only by colour

## 2026-10-22

- 748: upgrade NLDD design system from 0.8.92 to 0.10.0
- 754: dependency bump to address security advisory
- 747: contract hours (hours per week and start date) can be filled in when adding a user, not only when editing one

## 2026-10-19

- 703: (migration)(post-release actions) roles are split by what they let you do: `Gebruikersbeheerder` (was `Beheerder`) keeps users, labels, merken and contract hours and grants the roles; `Business Manager` (was `Business Development Manager`) may change every opdracht from Wies, not only its own; the `Applicatiebeheerder` (`STAFF_EMAILS`) keeps only Statistieken and Database and gets both roles once on deploy. A new page Beheer > Rollen shows what each role may do. After the deploy, remove `INITIAL_USER_EMAIL` from production, or every restart gives that account every role again
- 689: (post-release actions) new ODI start page (startpagina) at `/odi-startpagina/`
- 689: (migration) the recent-tasks list names each task by what it does ("Organisaties synchroniseren") instead of by its status
- 705: hidden organization units can no longer be set as opdrachtgever through the form or CSV import
- 711: the organization sync accepts patch versions of the overheid.nl export schema (2.6.x), stops with a clear error on a new minor or major version, and fails visibly instead of reporting success when it finds no organizations
- 707: (migration) the Updates tab of an opdracht decides on the colleague, not on their name, who may see a team change
- 693: the text on a role is called "Taken" everywhere; "Omschrijving" now only means the text on an opdracht. Editing is "wijzigen" everywhere and the view actions in a row menu read as "Profiel bekijken" and "Aanvraag bekijken".
- 693: the separate placement panel is gone. A person opens the colleague panel, where their opdrachten read as a cv: one labelled list per opdracht, with the role, the period and the "Taken". Empty "Taken" read "Niet ingevuld", so the placed colleague finds the pencil to fill them in.
- 693: an aanvraag on a team row opens its own panel, a filled role no longer does
- 693: wider side panel and clears every param it set when it closes.
- 693: "Toon meer" unfolds long text, a pencil no longer appears on an opdracht from another system where it opened nothing, and a placement that has not started carries no "Gepland" chip.

## 2026-10-07_2

- 709: fixed the organization sync importing 0 organizations after the overheid.nl export schema version changed to 2.6.13

## 2026-10-07

- 700: the WCAG 2.2 audit report is published at /toegankelijkheid/onderzoek/, readable without logging in, because the toegankelijkheidsverklaring in the DigiToegankelijk register links straight at it; the Toegankelijkheid page links to it too
- 690: removed the unused DEBUG-only "Opdrachtgevers" admin page (organization unit tree)
- 690: (migration)(post-release actions) the organisation picker nests agentschappen, zbo's, adviescolleges and inspecties under their ministry instead of in separate top-level type folders
- 692: Bezetting counts a role without hours as 0 instead of leaving the free hours unknown; the free-hours line says "uren niet overal ingevuld" so the number reads as an upper bound, and the role's own bar says "uren niet ingevuld" where it is wide enough
- 692: Bezetting has a search box on name or e-mail, shows 60 rows at a time with a "Meer tonen" button, and no longer offers the "Volledig ingezet" status filter
- 692: (migration) a role's description is optional on the model, so the "Rol bewerken" sheet no longer demands one; the member form never did
- 692: the card titles on Wie zit waar? and Aanvragen are level-2 headings, so a screen reader walking the headings no longer meets a level-3 heading straight after the page title (WCAG 1.3.1)
- 692: the page had two elements with the same id for the live region; the unused one is gone
- 692: Bezetting no longer has a horizontal scrollbar under the timeline on a wide window; the last month label hung past the edge of the track
- 692: a colleague whose roles exactly fill their contract now also says "uren niet overal ingevuld" when one of those roles has no hours recorded; that row said nothing at all
- 673: after changing a filter, keyboard focus stays on the filter you used instead of jumping to the top of the page; the same for other page parts that refresh in place
- 673: a screen reader now hears the number of results after a filter change, a notification after saving or deleting, and why a form was rejected, with the error read out at the field itself
- 673: saving or deleting a user, label, category, merk, team member or opdracht, and saving your profile, now confirms it with a notification, as the other saves already did
- 673: the notification after editing something says "is aangepast" instead of "is opgeslagen", so it reads differently from adding ("is toegevoegd") and deleting ("is verwijderd")
- 673: the notification after creating an opdracht no longer carries a "Bekijk opdracht" button: the opdracht's panel opens by itself
- 673: the filter groups in the sidebar are level-2 headings, so a screen reader walking the headings no longer meets a level-3 heading straight after the page title (WCAG 1.3.1)
- 673: the name fields on Mijn profiel tell the browser they are your given and family name (WCAG 1.3.5)
- 673: NLDD design system 0.8.82 → 0.8.92: field errors are `nldd-validation-list` items that the field itself hands to the screen reader, notifications show above an open panel and can be dismissed there, a radio group and the view switch are announced with the right count instead of "1 of 1", and the side panel tabs use `current`; forms carry `novalidate` so the server keeps judging them
- 699: the production image no longer ships pip, uv, git, vim, sudo, the docs and the tests
- 699: bump dependencies because of cve's

## 2026-09-24

- 684: the organisation picker (opdracht form and filter sheet) keeps its scroll position when a nested organisation is expanded; a click in a child row no longer bubbles to the branch row above it
- 660: (migration) contract hours per colleague, as periods with a start and end date kept by a beheerder on the user sheet, and hours per week on a role; Bezetting shows per consultant the role and the free contract hours, with a "deels beschikbaar" status; deleting a user asks for the day they left and ends the contract and the placements on that day; the privacy statement names both kinds of hours
- 660: the Bezetting filter row is a toolbar with an "Opdracht invoeren" action; the Business management sidebar is gone
- 660: form fields no longer show placeholder text; the label says what goes in
- 672: the user list has a sort control in the toolbar; it names the current order (achternaam A-Z by default) and offers achternaam Z-A, voornaam and most recently added
- 672: each row in the user list shows the colleague's merk and subgroep after the e-mail address
- 672: saving, adding or deleting a user returns to the user list as it was filtered, searched and sorted, instead of the unfiltered list
- 672: changing a filter on "Wie zit waar?" no longer resets the chosen sort order
- 667: the "dagen vrij" label on a short bench bar in the Bezetting timeline no longer has its leading digit cut off
- 667: the Bezetting filter options now show the correct number of matching consultants instead of always showing 1

## 2026-09-13

- 632: (post-release actions) new "Business management" page with a "Bezetting" timeline.
- 632: dummy data is now generated from one command with two size profiles — `load_dummy_data --profile base` (small, offline; used by `just setup` and the /staff/ "Dummy data genereren" button) and `--profile full` (large, syncs organizations).
- 636: the limited-visibility warning on finished and planned placements moved onto the placement's own row
- 636: finished and future opdrachten and plaatsingen are now visible to Business Managers (the BDM role) and support staff, instead of only to the opdracht owner
- 636: editing and deleting an opdracht now also requires the BDM role, so an owner outside that role no longer has edit rights
- 636: editing or deleting a team member now applies the same visibility rule as the sheet, so a finished or future placement hidden from a viewer can no longer be changed via a crafted request
- 653: pressing Enter quickly after typing no longer leaves the "Druk op Enter om te zoeken" hint hanging over the results

## 2026-08-21_2

- 642: fix "Meer tonen"/pagination on the card views (Wie zit waar? and Opdrachten) and the colleague assignment cards: all loaded cards now show instead of only the first 24

## 2026-08-21

- 631: (post-release actions) fix deselecting a user's last role not being saved when editing the user
- 638: focus no longer falls back to the top of the page after an htmx swap; it moves to the element that caused the swap, or to the first control in the new content
- 638: the skip link now also reaches the pages that extend `base_footer.html` (contact, faq, privacy, toegankelijkheid), which overrode the header block it sits in
- 634: typing in the search field now shows "Druk op Enter om te zoeken" while the list below is still showing the old results
- 634: the number next to a merk or label now says what it counts ("7 collega's") instead of being a bare badge
- 634: the "Kies een bestaande rol of maak een nieuwe aan" hint is gone; the dropdown already lists the roles and a "+ Nieuwe rol" option
- 634: the back link on the information pages said "Terug naar Wies" while you were already on Wies; it now says "Terug" and actually goes back to where you came from
- 634: links that open in a new tab now show an icon and say so for a screen reader
- 634: a plaatsing without an end date now reads "Vanaf 13 mei 2026" instead of "13 mei 2026 t/m heden", which suggested it ended today
- 634: "Wie zit waar?" no longer reshuffles its layout in steps as the window narrows: the filters fold away while the toolbar still has room, so the controls stay out in the open and the cards keep two columns instead of briefly dropping to one
- 618: the "Wie zit waar?" overview now shows cards, with a segmented control to see them per persoon (default) or per opdracht; an opdracht card shows the whole current team regardless of the active filters, and the list pages on those cards so a person or opdracht is never split across a page boundary
- 635: bump dependencies for security fixes
- 427: the whole interface now runs on the NLDD Design System instead of ROOS
- 427: (migration) dark mode - light, dark or "system" in the user menu, stored on your profile
- 427: creating an opdracht and editing team members happen in a sheet instead of on a separate page
- 427: "Wie zit waar?" loads more results on a "Meer laden" click instead of on scroll, so the footer stays reachable
- 427: fix the opdrachtgever "Meer" sheet counts ignoring the other active filters
- 427: fix an opdracht without roles missing from `/opdrachten/`; filtering on rol or expertise still hides it
- 525: logging in no longer dead-ends on a 500 page when the login callback fails, whatever the cause. The most common one is Keycloak having lost its authentication session (for example because the login screen was left open for too long); the login is then restarted once automatically, and if that fails as well the user gets a page explaining what happened. Any other failure gets its own page pointing at support, and is still reported to the team.
- 525: the "geen toegang" page pointed at wies-support@rijksoverheid.nl, which does not exist; it now points at wies-odi@rijksoverheid.nl
- 474: URLs and filters now use a uuid identifier instead of the sequential id, so records and overviews can no longer be enumerated by incrementing ids.
- 474: A filter value that matches nothing now shows a chip ("Onbekende rol", "Onbekend label", "Onbekend merk", "Onbekende opdrachtgever").

## 2026-08-04

- 463: (migration)(post-release actions) change "merk" to be a single select. "merk" now has its own table (`suborganization`).
- 463: make test actions more robust (work with newer versions of node and other location of djlint)
- 426: (migration)(post-release actions) log the client request metadata on audit and login events (BIO device logging). Removed the staff "Debug: request metadata" page
- 426: logout events are now logged alongside logins
- 503: fix the "Wie zit waar?", opdrachten and profiel overviews returning a 500 error when the side-panel `plaatsing`, `collega` or `opdracht` parameter contained a non-numeric value in the URL
- 503: fix opdracht aanmaken returning a 500 error instead of a validation message when the submitted form data contained a non-numeric service count
- 501: de opdracht-CSV-import maakt nieuwe collega's alleen nog aan als hun e-mailadres een toegestaan domein heeft (net als elders in de app); bestaande collega's (bijvoorbeeld uit OTYS) met een ander domein blijven gewoon bruikbaar.
- 483: inline editing now detects concurrent edits instead of silently overwriting. If the data changed since you opened the edit form, the form comes back with a warning that names the field and the value someone else entered, keeping your own input; Opslaan saves anyway, Annuleren shows the changed data. This covers every inline-editable field (including the team and period forms), and an edit submitted without the form's token (for example a page left open across a deploy) is likewise held back with the same warning instead of saved unverified.
- 480: the OIDC login now uses PKCE (S256) in the authorization-code flow. The government OIDC profile (OIDC-NLGov, sections 4.1 and 4.2.1) requires this for every client: https://gitdocumentatie.logius.nl/publicatie/api/oidc/
- 453: the statistics pages shows unique logins per day in stead of the total number of logins
- 498: harden ci: pin actions on sha, explicit permissions per action stage

## 2026-07-23

- 473: fix the opdrachtgever filter counts including planned placements that placement visibility hides from unrelated viewers
- 473: stop the inline-edit endpoint from revealing whether an object exists to users who may not edit it (a missing and a forbidden object now return the same response)
- 478: the user and opdracht CSV imports now reject files larger than 50 MB, so an extremely large file cannot exhaust a worker's memory
- 477: logging out is now only possible via the button (POST), no longer via a bare GET request
- 481: the production container no longer silently falls back to the local development settings (DEBUG on) when DJANGO_SETTINGS_MODULE is missing at startup; the startup script then defaults to the production settings (an explicitly provided value still takes precedence)
- 486: the opdracht and user CSV imports now show a graceful error message instead of a 500 when a value is too long for its field or the file is not valid CSV.
- 479: fix the "Wie zit waar?" and Gebruikers overviews returning a 500 error and showing "Wis filters" when the labels filter contained a non-numeric value in the URL
- 491: PR preview environments are now reliably removed when a PR closes and a preview can be rebuilt manually from the Actions UI; the weekly registry cleanup of old preview images is fixed
- 460: (migration)(add env vars) basic error monitoring — unhandled server errors (500) and failed background tasks are stored and shown on the statistics page, with a Mattermost notification.
- 460: A failing task is marked failed immediately instead of hanging until timeout.
- 493: (remove env vars) the background worker now runs on its own settings module (config.settings.worker) and no longer requires the OIDC credentials to be set at startup. locally worker now also uses its own dedicate .env file
- 494: add trivy container scanning as recurring action
- 482: the Content-Security-Policy for scripts no longer allows inline JavaScript (`script-src 'self'`). All scripts and click/keyboard handling have been moved to external JS files
- 482: the htmx history cache is now disabled on all pages instead of only on the assignments overview and the placements table; navigating back now always fetches a page fresh everywhere.
- 496: fix the PR preview cleanup never running: its first step called `gh` without `--repo` in a job that has no checkout, so it failed immediately and the ZAD deployment and PR-tagged images of every closed PR were left behind
- 497: bumped dev/CI dependencies and GitHub Actions
- 497: the production images (web/worker) no longer contain dev/test tooling, reducing the runtime attack surface
- 479: fix the "Wie zit waar?" and Gebruikers overviews returning a 500 error and showing "Wis filters" when the labels filter contained a non-numeric value in the URL; such a value is now ignored, just like the organization and role filters.
- 491: PR preview environments are now reliably removed when a PR closes, preview images build on every push regardless of merge conflicts or CI status, previews also build when a draft PR is marked ready for review, and a preview can be rebuilt manually from the Actions UI; the weekly registry cleanup of old preview images is fixed

## 2026-07-20

- 487: login now binds an account to its OIDC subject (`sub`) instead of the email address alone, and rejects a token whose email is already bound to a different `sub`; this prevents account takeover when the token's email claim cannot be fully trusted
- 487: login now requires the OIDC email to be verified (`email_verified`), rejecting the login otherwise
- 487: production now refuses to start unless OIDC_DISCOVERY_URL uses https, protecting OIDC signature validation

## 2026-07-17

- 468: fix the opdracht Updates tab revealing colleague names of planned or ended placements, which the Team tab hides from everyone except the placed colleague and the BM-owner

## 2026-07-15

- 456: fix onboarding wizard's Merken picker rendering broken on pages that don't load the filter/side-panel stylesheets
- 456: fix multiselect dropdown (e.g. Merk in the profile onboarding) being unreachable when the trigger sits low on the screen

## 2026-07-08_3

- 443: add a Veelgestelde vragen (FAQ) page with an accordion, linked from the sidebar footer.
- 443: compact sidebar footer — FAQ, Privacy, Toegankelijkheid and Contact now sit under one "Over Wies" heading
- 450: bump Django to 6.0.7 (security release)
- 449: fix icons/styling occasionally rendering broken after a deploy. fixed by including `Cache-Control: no-store` on HTML responses
- 449: fix edit-pencil (and other inline-edit) icons rendering grey on pages that don't load `side_panel.css`. Moved inline-edit styling to the global `base.css`.

## 2026-07-08_2

- add css comment to trigger styling errors after deploy
- 446: the search field now commits on blur — trimming or clearing the text and clicking away updates the URL/results, without needing Enter or the magnifier

## 2026-07-08

- 438: fix assignment owner link in the assignment side panel so it points back to the page the user is on (instead of the `/assignments/` page)
- 444: staff can reset their own onboarding wizard from the database page (for demos)
- 430: (migration) first-login onboarding wizard — welcome + explanation of the tabs, fill in your profile with labels, and for placed consultants a step to check their own opdracht. Adds `User.onboarding_completed_at` to remember when the wizard was finished or skipped.
- 425: add debug page for request metadata to determine appropriate IP gathering in production
- 439: fix dates showing a capitalized month ("30 Jun 2027") in the "Wie zit waar?"-overzicht ("Tot"-kolom) and the opdracht-zijpaneel teamlijst; they now use the lowercase Dutch abbreviation ("30 jun 2027")

## 2026-07-02

- 402: each filter group now shows its top-3 options plus a "Meer" button that opens a modal with all options (searchable, alphabetical); selected options sort to the top and stay visible even outside the top-3. The modal applies its selection only on "Filter toepassen" (closing without applying discards it), consistent with the opdrachtgever picker
- 402: search now runs on Enter or the magnifier (not on every keystroke) and keeps its text instead of becoming a chip; org suggestions still load live while typing
- 402: added a "Wis alle filters" button next to the active filter chips, so the chips and the clear-all action read together above the results
- 402: fixes — "Toon meer/minder" label now updates; clearing the search no longer leaves a stale term or a missing × button
- 417: remove `ModelBackend` from `AUTHENTICATION_BACKENDS`; `AuthBackend` now inherits from `ModelBackend` so group permissions keep resolving via a single backend, but there is no second password-login path)
- 334: Add privacy declaration and beheer document. The in-product privacy page is regenerated via `manage.py generate_privacy_html`
- 410: fix privacy leak (#383) where non-active plaatsingen were shown to everyone; ended and future (not-yet-started) plaatsingen are now only visible to the placed colleague and the opdracht's Business Manager, each with a privacy note and an "Afgelopen"/"Gepland" chip, consistently across the opdracht team list, the team count, the standalone plaatsing-pagina (`?plaatsing=N`, which was reachable by guessing the URL), the "Wie zit waar?"-overzicht and the profiel-overzicht. The security.txt is now accessible, it was hidden behind the SSO wall.

## 2026-06-24

- 411: (migration) fix assignment updates tab error when there is old unmigrated data
- 413: fix that teammembers on assignment can be removed
- 372: the BM-owner (and support staff in `STAFF_EMAILS`) can delete wies-sourced opdrachten, with a confirmation modal and an audit-trail event; both create and delete now snapshot the rollen (with who filled them) and the opdrachtgevers

## 2026-01-16

- 398: bug fixes — Business Manager link no longer breaks the page and now survives editing/cancelling (#395), only the pencil icon opens inline edit (links and "Toon meer" no longer trigger edit mode), clicking a team member opens the panel via htmx again instead of a full page reload, team period changes now show in updates (#393), no more HiddenInput widget warnings (#389)
- 397: fix team-edit "Neem opdrachtperiode over" checkbox rendering as checked for rows whose effective period differs from the assignment

## 2026-06-11

- 392: support staff (users in `STAFF_EMAILS`) can now edit assignments, even when not owner
- 390: reduce the memory footprint of org sync task to approximately half

## 2026-06-10

- 368: (migration) placement periods can now be set independently from the assignment period via inline-edit on the placement panel; team cards are clickable and open the placement panel
- 368: assignment team form redesigned — separate "Aanvraag toevoegen" and "Geplaatste consultant toevoegen" buttons with progressive field reveal
- 368: lock icon on externally managed fields (e.g. OTYS)
- 368: merge duplicate assignments tool in beheer — preview and confirm UI to combine assignments with the same name, owner, and primary client
- 368: BM can now edit service descriptions (role omschrijving) via inline-edit
- 368: fix that mutliple team members during assignment creation are correctly persisted (became requests before)
- 374: (migration)(remove env vars) remove super users and remove automatic generation during container start
- 331: restore organization breadcrumbs in opdracht side panel; breadcrumb links stay on the page you came from (aanvragen or wie-zit-waar)
- 331: log audit events for changes to the looptijd (start/end date) and team (rollen + plaatsingen) on opdrachten
- 331: restore the ability for placed consultants to edit the opdracht name
- 331: show open rollen (aanvragen) first in the team list again
- 331: fix team-edit silently wiping placement metadata (specific-dates, source_id) on every save by round-tripping Service/Placement PKs through the formset

## 2026-06-01

- 343: remove explicit container name to improve worktrees experience
- 343: remove django admin
- 342: fix "Nieuwe gebruiker" form silently failing on duplicate e-mail — error is now shown inline next to the e-mailveld (regressie van #322)
- 341: Add placement panel: clicking a row in "Wie zit waar?" now shows placement-specific info (role, description, period) instead of the generic colleague profile
- 341: UX improvements for assignment detail panel: text buttons, compact team cards, floating toast on save
- 341: Rename "Vacatures" to "Aanvragen" throughout the UI
- 341: UX improvements for the assignment create form: rename "Diensten" to "Rollen", clarify labels and help text
- 341: Prevent side panel and modals from closing on backdrop click while editing
- 341: Make entire inline-edit row clickable (not just the pencil icon)
- 341: Fix sidebar filter scroll: dynamically adjust max-height for header offset
- 324: replace raw HTML with JRC components across templates and include roos.css
- 324: add sortable Tot column to placement table
- 336: fix user CSV import to accept `;` delimiter and files with UTF-8 BOM
- 336: fix assignment CSV import to accept files with UTF-8 BOM
- 332: fix CSV import collapsing multiple placements onto one Service (e.g. two `Architect` rows on JusticeLink hid one team member); each placed row now gets its own Service, re-uploads stay idempotent
- 332: (migration) split existing CSV-sourced Services that have >1 Placement so each Placement gets its own Service (OTYS-sourced services untouched)
- 320: move /staff content to instellingen
- 320: rename instellingen to beheer
- 320: remove database dump download/upload and 'Sync OTYS' actions
- 320: guard destructive /staff/ actions (clear data, load dummy data) behind the `ENABLE_DESTRUCTIVE_STAFF_ACTIONS` env var
- 320: add usage dashboard for staff members

## 2026-05-11_2

- 322: (migration) deduplicate Colleague and User records and make Colleague and User unique constraint case-insensitive
- 322: fix duplicate Colleague creation on user create/update by reusing an existing unlinked Colleague with the same email (case-insensitive)
- 322: treat email as case-insensitive in user create/update uniqueness checks

## 2026-05-11

- 326: django security update to 6.0.5
- 311: full inline editing on assignments via the new editables system (declarative `EditableSet` per model, single generic HTMX endpoint, reused by full-page forms); row-level permissions in `wies/core/permissions.py`.

## 2026-05-05

- 319: fix user import non-utf8
- 319: fix user import check existence case insensitive
- 304: (migration) register assignment edit events and display on 'Updates' tab
- 304: change dummy data to 50/50 split wies/otys sources
- 304: bump jinja-roos-components to 0.5
- 309: add sidebar footer with links to privacy, toegankelijkheid, contact and GitHub
- 309: add privacy, toegankelijkheid and contact pages
- 309: make sidebar sticky so footer stays visible during scroll
- 58: add logout button to profile and no-access pages
- 58: on logout, clear Django session and redirect to Keycloak's OIDC end_session endpoint
- 58: force credential re-prompt after logout via a session-scoped post_logout cookie + prompt=login, preventing silent re-auth until the browser is closed

## 2026-04-23

- 303: fix that clearing search filter inside client filter re-evaluates list
- 303: fix that clearing org without placements works
- 303: remove inactive tree search code in js
- 280: extend business manager mailto link with pre-filled subject and email body
- 268: add assignment creation form with services, org picker, and inline skill creation
- 268: add success toast notification after assignment creation
- 308: tag preview images per PR commit (pr-N-<sha>) to enable per-commit preview deployments
- 308: add weekly registry GC workflow via snok/container-retention-policy (30-day cut-off, keeps 1 most recent per image, excludes main/latest/release tags)
- 308: show app version on instellingen page
- 308: fix layout overflows (horizontal scrollbar, page height vs header)

## 2026-04-15

- 302: remove migration func and restore ci actions

## 2026-04-13_3

- 299: add func to migrate old data

## 2026-04-13_2

- 273: (squashed migrations) split out rijksauth app

## 2026-04-13

- 279: show historic placements and assignment (only to user themselves and assignment bm)
- 279: introduce editable userprofile
- 279: when colleague has multiple roles on 1 assignment, show on 1 line
- 287: bump zad-actions/deploy to v4
- 281: fix label delete bug introduced in 266
- 282: refactor UI polish, accessibility, and colleague model improvements
- 282: add location icons to assignment cards and colleague panel
- 282: fix XSS, input validation, and accessibility issues
- 282: show service description in team and colleague sidepanels
- 282: redesign placement table columns (Wie, Wat, Waar)
- 282: improve contrast: black links, headings, and icons (WCAG AA)
- 282: add RVO date, textarea, and checkbox widget templates
- 266: (migration) enforce uniqueness on Colleague.email + Colleague.source
- 266: always create Colleague for Users
- 266: (migration) move labels from User to Colleague
- 265: fix opdrachten filter to only consider skills on open services
- 265: make search bar on assignments page same as on wiezitwaar page
- 261: (new env var) move db admin from `/djadmin/db/` to `/staff/`, use SSO login instead of superuser login, access controlled by `STAFF_EMAILS`
- 262: make sidepanels the same between 2 pages
- 262: (migration) change status from assignment to service: (CONCEPT, OPEN, GESLOTEN)
- 251: fix that placement table shows org labels instead of org names
- 251: confirm search by enter press
- 251: add search suggestions: organizations found by abbreviation
- 253: use zad-actions v3
- 245: enable loading initial user via env var (also in production)
- 246: bump htmx to 2.0.8
- 246: bump Python to 3.14
- 246: bump Debian base image to trixie (Debian 13)
- 246: bump ruff to 0.15.6
- 246: bump GitHub Actions: login-action v4, build-push-action v7, setup-node v6
- 246: bump jinja-roos-components (RVO design-tokens 2.2.0, component-library 4.19.0, @nl-rvo/assets 1.0.0)
- 246: remove vendored RVO CSS and npm dependency — now served via jinja-roos-components
- 246: remove Node.js build stage from Dockerfile
- 246: migrate button classes from utrecht-button to rvo-button
- 246: rename color token logoblauw to lintblauw
- 253: persist filter and sort parameters in URL

## 2026-03-17_2

- 247: fix migration that there's only a single primary client
- 283: Implement HTMX for content swap in side panel
- 283: Align 'Toon meer' button with filterbar
- 283: Fix bug opdrachtgever not appearing on 'open opdrachten'
- 283: Show single org in filter when only 1 selected

## 2026-03-17 (invalid, use 2026-03-17_2)

- 221: include business manager assignments in colleague sidepanel
- 221: show period on assignment cards in colleague side panel
- 241: also delete organizationunits from admin db
- 164: introduce actions to automatically deploy on tag and PR
- 192: Add assignments page with organization hierarchy filter, multiselect role filter, and compact card layout
- 192: Support importing OPEN assignments via CSV
- 192: (migration) change VACATURE -> OPEN
- 220: support multiple organizations per assignment
- 220: (migration) add AssignmentOrganizationUnit.role (PRIMARY, INVOLVED)
- 220: make dummy data correct

## 2026-03-06

- add endpoint to worker container for health checks

## 2026-03-05

- 189: Add multi-select checkbox filters
- 189: Add multi-select dropdown in user create/edit modal
- 189: Add reusable multi_select component with search, clear, and keyboard support
- 185: improve docker-compose: remove container names, handle SIGTERM/SIGINT, change to port 8080
- 185: introduce js testing. `just test` runs both, `just test django` / `just test js` run individually
- 185: introduce small starting dataset and add `just load-full-data` for loading large dataset
- 185: (migration) introduce long running tasks through `db_worker` service
- 185: (migration) introduce hierarchial organization structure and synchronization
- bump django to 6.0.3

## 2026-03-03_3

- fix gunicorn, not using control socket

## 2026-03-03_2

- fix startup script not crashing on existing superuser
- fix django container properly waiting for db availability

## 2026-03-03

- 200: switch to PostgreSQL
- 200: run multiple workers in production
- 188: Scaling image on colleague card
- 201: fix pagination

## 2026-02-25

- 199: add db export and import functions for db migration
- 191 and others: bump ruff, gunicorn and cryptography (security)
- 176: Fix that externally managed assignment can not be edited
- 176: Filter out historical placements
- 172: Move dummy_data.json to wies/core/fixtures/
- 149: Change `/plaatsingen/importeren` to `/opdrachten/importeren`
- 149: Change home page from redirect to `/plaatsingen/` to serve placements directly at `/`
- 139: Skip login page, redirect directly to Keycloak (SSO-Rijk)
- 139: Improved "no access" page with context-specific messages based on email domain
- 139: Add `ALLOWED_EMAIL_DOMAINS` setting for ODI email validation
- 139: Add email domain validation to user create, edit and CSV import
- 147: Add security headers (CSP, Permissions-Policy, HSTS, etc.)
- 147: Serve vendor assets (htmx, RVO CSS) locally instead of from CDN
- 143: Bump Django from 5.2.9 to 6.0.1
- 144: Drop django-extensions
- 150: Add Wies logo to navbar item "Wie zit waar?"
- 162: Add pre-commit, ruff, djlint, pytest and coverage report
- 162: Add .editorconfig
- 162: Add GitHub action for labeling pre-commit PRs with label dependencies
- 162: Change formatting according to styling rules
- 161: Fix that BM link no longer resets active filters
- 163: Generalize assignment import to be brand independent
- 177: Refactor app layout: grid-based structure with collapsible sidebar, menubar, mobile responsive
- 177: Refactor base.html to use template includes (menubar, header_logo, filter_sidebar)
- 177: Mobile friendly screens: full-screen overlays for filters, side panel and modals
- 177: Refactor filter JS: extract shared functions to filter_utils.js
- 177: Clean up CSS/JS: CSS custom properties, overlay close registry, extract modals.css
- 177: Add animations to panels and sidebar
- 177: with env var SKIP_OIDC, skip login during development
- 181: Bump django security release

## 2026-01-19

- 136: fix bug with label filters returning wrong answers
- 136: (migration) Change ordering of filters: ministry, client, skill, labels alphabetically, period
- 136: Increase side panel width

## 2026-01-16

- 127: move placement filter in page, with chips
- 127: remove banner, remove jump in sidepanel, wider content
- 132: Update urls & dates from english to dutch
- 135: Styling menu items, adjust Layout, assignment not clickable, back button in side panel
- 133: Add 'Business Manager', change 'Beschrijving' (former 'Extra info') on assignment panel
- 133: (migration) Change assignment.extra_info to max 5000 chars
- 133: Add possibility to edit name and description of assignment by business manager and consultants working on assignment
- 133: Fix ministry and client link from side panel triggering filter

## 2026-01-14

- (backwards incompatible) clean slate - start over with only essential 4W functionality
- Change login to only pass when user is in database
- Remove login requirement from logout endpoint
- Remove possibility to switch off authentication
- Developer is added as user from env vars during setup
- Generalized modal css from filter bar
- Introduce roles (groups) Beheerder, Consultant, Business Development Manager
- Users page with filtering, search, create, edit and delete (only admins)
- Add tests for authentication and user views
- Introduce forms.py/RVOMixin to enable style the form with roos
- Add /users/import csv upload for sourcing starting userlist
- Upgrade to jrc 0.3
- Remove actions menu on assignment
- Introduce "wies" as extra source on records
- Developer user during setup now gets all roles
- Add /placements/import csv upload for sourcing RIG placement list
- Upgrade to django 5.2.9 for security patch
- (migration) Remove hours_per_week on service and placement
- (migration) Make email unique in db
- Fix that RVOMixin uses proper jinja environment (enabling components and other functions)
- 114: Implement right-side panel with colleague and assignment details
- 114: Add support for combining panel & filter URLs
- 114: Remove legacy detail pages
- 114: Add filtering for clients and ministries from panel
- 113: replace brand table with label system for more flexibility
- 113: dedicated admin page for user and label management
- 113: move django admin panel to `/djadmin/`
- 113: fix enter press in user search does not trigger user create
- 113: generalized user_form_modal -> generic_form_modal
- add wies email adress to no-access page
- 102: Add Event model with events 'User.create', 'User.update', 'User.delete', 'Login.success', 'Login.fail'
- 123: Side menu instellingen pagina fully to left
- 123: Styling navigation
- 123: Delete functionality to modal
- 123: Update behaviour gebruikers and labels table rows
- 123: Update showModal behaviour for closing
- 123: Change layout user modal
- 123: Aligned modals
- bump authlib due to path vulnerability

## 2025-10-09

- add period filter to placement page
- add end date of current placement to colleague list
- add availability sorting to colleague list
- (backwards incompatible) change assignment status. new list: LEAD, VACATURE, INGEVULD, AFGEWEZEN
- changed that assignment phase is computed instead of assigned
- changed to also unavailble colleagues are shown when checking out matches
- fix source data to have correct Placement.period_source
- bump authlib dependency due to security patch
- saved note redirects to notes tab, whitespace underneath note form, always show note form
- changed availability timeline: dont show placements outside range
- changed availability timeline: brand and ODI skill filter added to modal, removed client and ministery
- added to availability timeline: start month input
- added search to main navigation
- added search results page
- bump django to 5.2.7 due to CVE (unaffected)
- update clients page
- update page names
- clean up css
- improve query performance
- introduce pagination on placements and colleagues
- remove dashboard page
- move brand filter inside modal
- upgrade rvo token and components to latest
- change tag styling
- introduce "VACATURE" entries in dummy data

## 2025-09-19

- update dependencies to latest, including django security release
- fix that a cancel action on create/edit/remove takes user back to page from which action was perfomed
- add breadcrumbs on client detail page
- add underline active state to main tabs

## 2025-08-21

- add user profile page with RVO tab navigation (Overzicht, Opdrachten, CV, Instellingen)
- link user accounts to colleague profiles via email matching
- add auto-create colleague on login
- add profile edit functionality through existing colleague update form
- add Colleague.email, remove duplicates in dummy data
- add search on assignment "Extra info"
- add possibility to take over hours per week from service
- fix Placement update form dynamic field visibility
- fix RVO mixin to have email and numberfield
- add notes: create and list from assignment detail page
- add possibility for primary action on filter group
- add create assignment button and move organisation into filter modal
- split assignment page into two tabs: services and notes
- nest placement creation under service
- update looks of services/placements
- add link to relevant colleague page for matching

## 2025-08-18

- add dashboard page as landing page with summary cards
- add summary cards to dashboard, clients and assignment detail pages
- add clickable table rows with hover states to all dashboard tables
- add service layer for statistics calculations across all pages
- change environment variables into .env file
- add openidconnect authentication
- update colleague page with RVO design system components and improved layout
- consolidate CSS files - move placement styles to custom.css
- fix Python import statements placed incorrectly within functions
- standardize RVO/Utrecht design system class usage across templates
- fix assignment page filter context and navigation layout
- add service.otys api module
- add syncing between OTYS IIR and wies colleagues

## demo-2025-08-11

- add gunicorn for production server
- add whitenoise for static file serving
- change that you only need container start for production
- add db admin page `/admin/db/`
- change settings into `local` and `production`
- change `production` settings
- change dummy data: remove illogical combination, add more
- add WRITABLE_FOLDER env var for db
- fix static files not found
- remove rvo assets from static files and add as dependency
- add syncing between exact and wies colleagues

## demo-2025-08-04

...
