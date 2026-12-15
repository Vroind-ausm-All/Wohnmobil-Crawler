# Rechtstexte der Plattform – Erstfassungen (F21, P8c-05)

> **ENTWURF – keine Rechtsberatung.** Erstellt am 14.12.2026 auf Wunsch des Betreibers („erstelle hier eine Erstfassung, die ich dann
> prüfen lasse“). Die Texte beschreiben, **was die Software tatsächlich speichert und tut** (Stand Integrationszweig, Schema v24), damit
> die rechtliche Prüfung auf Fakten aufsetzt. Vor dem ersten zahlenden Kunden durch eine Anwältin/einen Anwalt (IT-/Datenschutzrecht)
> prüfen und anpassen lassen. Nicht ungeprüft veröffentlichen.

| Datei | Inhalt | Zustimmung |
|---|---|---|
| [AGB-ENTWURF.md](AGB-ENTWURF.md) | Nutzungsbedingungen SaaS (nur Unternehmer, B2B) | bei Registrierung (P8b-03), versioniert |
| [AV-VERTRAG-ENTWURF.md](AV-VERTRAG-ENTWURF.md) | Auftragsverarbeitung nach Art. 28 DSGVO mit Anlage 1 (Gegenstand, Daten), Anlage 2 (TOM), Anlage 3 (Unterauftragsverarbeiter) | bei Registrierung, versioniert |
| [DATENSCHUTZ-PLATTFORM-ENTWURF.md](DATENSCHUTZ-PLATTFORM-ENTWURF.md) | Datenschutzerklärung für Website, Registrierung, Kundenkonto, Bezahlung | Information (keine Zustimmung) |

Nicht hier: die Datenschutzhinweise des **Ankaufsportals** eines Kunden (`config.yaml → portal → impressum`) – dort ist der Kunde selbst
Verantwortlicher; Vorlage dafür bleibt Aufgabe des Kunden bzw. eine spätere Vorlage.

## Platzhalter

`[ANBIETER]` Firma des Betreibers mit Rechtsform · `[ANSCHRIFT]` · `[VERTRETEN DURCH]` · `[E-MAIL]` · `[DOMAIN]` (F16, noch offen,
voraussichtlich bei IONOS) · `[GERICHTSSTAND]` · `[DATENSCHUTZBEAUFTRAGTER]` (falls bestellt) · `[ZAHLUNGSANBIETER]` (F18) ·
`[HOSTER]` · `[TARIFE]` (F19, später) · `[VERSION]`/`[DATUM]`.

## Fragen an die rechtliche Prüfung

1. **Rolle des Betreibers:** Auftragsverarbeiter für die Fachdaten des Kunden (Inserate, Verkäufer, Team) – Verantwortlicher nur für
   Kundenkonto, Abrechnung und Plattform-Protokolle. Trägt diese Abgrenzung?
2. **Inserate fremder Börsen in Suchagenten-Mails:** Der Kunde leitet seine eigenen Benachrichtigungs-Mails an seine Eingangsadresse weiter
   (F3). Die Verantwortung für die Nutzung der Börsen-Inhalte (Nutzungsbedingungen der Börse, Urheber-/Datenbankrecht, DSGVO bei
   Anbieternamen) liegt beim Kunden – ausreichend in AGB § 5 geregelt?
3. **Haftungsbegrenzung** für Bewertungen/Max-EK (Schätzungen) und die §25a-Kalkulation (keine Steuerberatung) – AGB § 7.
4. **Klarna und Überweisung im Abo:** ob der gewählte Zahlungsanbieter Klarna für wiederkehrende B2B-Zahlungen anbietet, ist **zu prüfen**
   (siehe `docs/PHASE8-SAAS.md`, F18). Zahlungsarten in AGB § 4 erst nach der Anbieterwahl festschreiben.
5. **Aufbewahrung** der Kaufunterlagen (10 Jahre, nur Meldung) und Löschung nach Vertragsende (AV § 10) – Fristen bestätigen.
6. **Drittlandübermittlung:** abhängig von Hoster, Mail- und Zahlungsanbieter (Anlage 3) – vor Vertragsschluss je Anbieter klären.
7. **Verbraucher ausgeschlossen:** Registrierung nur für Unternehmer (§ 14 BGB) – reicht die Bestätigung bei der Registrierung?

## Versionierung (Umsetzung in P8b-03/P8c-05)

Jede veröffentlichte Fassung erhält eine Version (`AGB 1.0`, `AVV 1.0`). In `plattform.sqlite` wird je Kunde gespeichert, welcher Version
wann zugestimmt wurde; eine neue Version verlangt die Zustimmung beim nächsten Login, alte Zustimmungen bleiben nachweisbar.
