# Opdrachten importeren in Wies

Met het voorbeeldbestand (`opdracht_import_voorbeeld.csv`) kun je in één keer meerdere opdrachten, met de collega's die erop zitten, in Wies zetten. Het bestand bevat een paar voorbeeldrijen. Vervang die door je eigen gegevens en laat de eerste rij (de kolomnamen) ongewijzigd.

Het ingevulde bestand upload je op [wies.rijksorganisatieodi.nl/opdrachten/importeren](https://wies.rijksorganisatieodi.nl/opdrachten/importeren). Daar download je ook het voorbeeldbestand, deze toelichting en de koppeltabel voor opdrachtgevers. Om te mogen importeren heb je in Wies de rollen Business Manager én Gebruikersbeheerder nodig.

## Hoe het bestand werkt

- **Eén rij per collega op een opdracht.** Zitten er drie collega's op een opdracht, dan heeft die opdracht drie rijen.
- **Rijen met dezelfde opdrachtnaam horen bij dezelfde opdracht.** De opdrachtgegevens (beschrijving, business manager, opdrachtgevers, datums) hoef je alleen op de eerste rij in te vullen. Op de volgende rijen volstaan de naam van de opdracht en de consultantkolommen (zie _Wies_ in het voorbeeld).
- **Een rol zonder consultant wordt een open aanvraag.** Vul je alleen `Consultant - Rol` in en laat je de naam en het e-mailadres leeg, dan komt de rol als open aanvraag bij de opdracht te staan (zie _Cloud Migratie_ in het voorbeeld).
- Lege velden zijn toegestaan, behalve de opdrachtnaam.

## Kolommen

### Opdracht

| Kolom                                           | Toelichting                                                                                                                                                                   |
| ----------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `Opdracht - naam`                               | Naam van de opdracht. Verplicht. Rijen met dezelfde naam worden samengevoegd tot één opdracht.                                                                                |
| `Opdracht - beschrijving`                       | Een langere beschrijving. Hoe vollediger, hoe beter de opdracht te vinden is. Staat er een komma in de tekst, zet de tekst dan tussen aanhalingstekens (Excel doet dit zelf). |
| `Opdracht - startdatum`, `Opdracht - einddatum` | Notatie **DD-MM-JJJJ**, bijvoorbeeld `01-02-2026`.                                                                                                                            |

### Business manager

| Kolom                                                    | Toelichting                                                                                                                                                                                                                                                                      |
| -------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `Business manager - voornaam`, `- achternaam`, `- email` | De business manager van de opdracht. Is het e-mailadres ingevuld, dan zijn voor- en achternaam verplicht. Heeft deze persoon nog geen account, dan maakt Wies er een aan, zonder rol.                                                                                            |
| `Business manager - merk`                                | Het onderdeel of programma waar de business manager onder valt, bijvoorbeeld `Rijks ICT Gilde`, `Rijksconsultants` of `I-Interim Rijk`. Gebruik de naam zoals die in Wies staat; een onbekend merk is een fout. Het merk wordt alleen gezet bij iemand die nog geen account had. |

### Opdrachtgevers

| Kolom                                        | Toelichting                                             |
| -------------------------------------------- | ------------------------------------------------------- |
| `Opdrachtgever 1 URL`                        | De belangrijkste opdrachtgever.                         |
| `Opdrachtgever 2 URL`, `Opdrachtgever 3 URL` | Optioneel, voor opdrachten met meerdere opdrachtgevers. |

Voor opdrachtgevers gebruikt Wies het register van [organisaties.overheid.nl](https://organisaties.overheid.nl). In de kolommen hoort dus de URL van een organisatie in dat register, niet de naam zoals die in OTYS staat.

#### Opzoeken in de koppeltabel

Voor de meeste opdrachtgevers is die URL al opgezocht. De koppeltabel (`opdrachtgevers_koppeltabel.xlsx`, te downloaden op de importeerpagina) bevat voor ruim 600 bedrijfsnamen uit OTYS de bijbehorende URL. Zo gebruik je het:

1. Zoek in de kolom `Bedrijfsnaam (OTYS)` de opdrachtgever op zoals die in OTYS staat, bijvoorbeeld `AZ / Directie Bedrijfsvoering`. Ook op `Relatie intern ID` kun je zoeken.
2. Kopieer de waarde uit `URL organisaties.overheid.nl` ongewijzigd naar de kolom `Opdrachtgever 1 URL` (of 2 of 3).
3. Controleer in `Organisatie (pad)` waar de organisatie in het register hangt, en in `Koppeling` hoe precies de match is:

| Koppeling                | Betekenis                                                                                                | Wat doe je?                                                                                                |
| ------------------------ | -------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------- |
| `exact`                  | De OTYS-naam is precies dit onderdeel in het register.                                                   | Overnemen.                                                                                                 |
| `bovenliggend onderdeel` | Het onderdeel zelf staat niet in het register; de URL wijst naar het dichtstbijzijnde onderdeel erboven. | Overnemen, of op organisaties.overheid.nl een preciezer onderdeel zoeken als je weet waar de opdracht zit. |
| `alleen ministerie`      | Alleen het ministerie kon worden gevonden (bijvoorbeeld bij `BZ / Overig`).                              | Overnemen, of zelf een preciezer onderdeel zoeken.                                                         |
| `niet gevonden`          | Er is geen passende organisatie in het register gevonden; de URL is leeg.                                | Zelf zoeken (zie hieronder), of de kolom leeg laten.                                                       |

#### Zelf opzoeken

Staat de opdrachtgever niet in het Excel-bestand, of wil je een preciezer onderdeel? Zoek de organisatie dan op [organisaties.overheid.nl](https://organisaties.overheid.nl) en kopieer de URL uit de adresbalk, bijvoorbeeld `https://organisaties.overheid.nl/11906/Justitie_en_Veiligheid` voor het ministerie van Justitie en Veiligheid. Je kunt ook een onderdeel kiezen, zoals een directoraat-generaal of directie. Of de URL eindigt op een `/` maakt niet uit. Een URL die Wies niet kent, is een fout.

### Consultant

| Kolom                                              | Toelichting                                                                                                                                                                                     |
| -------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `Consultant - Rol`                                 | De rol op de opdracht, bijvoorbeeld `Software Engineer` of `UX designer`. Houd zo veel mogelijk de rollen aan die al in Wies staan. Een rol die nog niet bestaat, wordt automatisch aangemaakt. |
| `Consultant - Voornaam`, `- Achternaam`, `- email` | De collega op de opdracht. Is het e-mailadres ingevuld, dan zijn voor- en achternaam verplicht. Heeft deze persoon nog geen account, dan maakt Wies er een aan, zonder rol.                     |
| `Consultant - Merk`                                | Het onderdeel of programma van de consultant, net als bij de business manager.                                                                                                                  |

## Aandachtspunten

- **Wies filtert niet.** Alles wat in de CSV staat, komt ongewijzigd in Wies te staan. Zet er daarom geen gevoelige persoonsgegevens in (zoals privéadressen, BSN of gegevens over gezondheid). Moet een opdracht verborgen blijven, laat die dan helemaal weg uit de CSV.
- **E-mailadressen** moeten een overheidsadres zijn (bijvoorbeeld `@rijksoverheid.nl`). Staat een collega al in Wies, dan wordt die herkend aan het e-mailadres. Controleer de spelling: een tikfout levert een nieuwe, dubbele collega op.
- **Opslaan** als CSV (UTF-8). Zowel komma's als puntkomma's werken als scheidingsteken.
- **Opnieuw uploaden vervangt de vorige import.** Upload je de CSV opnieuw, dan verwijdert Wies eerst alles wat met eerdere uploads is aangemaakt en verwerkt daarna het nieuwe bestand. Upload daarom altijd de volledige sheet, niet alleen de nieuwe of gewijzigde rijen. Geïmporteerde opdrachten zijn in Wies zelf niet te bewerken: wijzigingen doe je in de sheet, die je daarna opnieuw uploadt. Accounts die een eerdere upload aanmaakte, blijven wel bestaan.
- **Fouten slaan alleen die opdracht over.** Bevat een rij een fout (bijvoorbeeld een onbekende URL of een ongeldige datum), dan slaat Wies de hele opdracht van die rij over en importeert de andere opdrachten wel. Wies meldt per rij wat er mis is, en je kunt je bestand terug downloaden met een extra kolom `Fout`: daarin staat bij elke overgeslagen rij waarom. De rijnummers in de meldingen kloppen met dat bestand. Verbeter de rijen, haal de kolom `Fout` weer weg (of laat hem staan: Wies negeert hem) en upload het volledige bestand opnieuw; zolang een opdracht een fout bevat, staat hij niet in Wies.

Vragen? Neem contact op met het Wies-team.
