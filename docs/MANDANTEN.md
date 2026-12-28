# Mandantenbetrieb – mehrere Firmen auf einem Server (Phase G2, ADR-033)

Ohne Mandanten läuft alles wie bisher: ein Betrieb, `config.yaml`, Daten in `daten/`. Der Mandantenbetrieb ist **zusätzlich**
und wird nur mit `python scout.py app --mandanten` aktiv. Vorher die Checkliste `docs/PILOTBETRIEB.md` abarbeiten.

## Grundsatz: getrennte Datenbanken statt Mandanten-Spalte

Jede Firma bekommt einen eigenen Ordner `mandanten/<kennung>/` mit

| Inhalt | Pfad |
|---|---|
| eigene Einstellungen (nur Abweichungen von `config.yaml`) | `mandant.yaml` |
| Datenbank, Fotos, Dokumente | `daten/anzeigen.sqlite`, `daten/fotos/` |
| Sicherungen | `daten/sicherungen/` |
| Bericht, Protokolle des Suchlaufs | `ausgabe/` |
| gespeicherte Seiten für den Import | `import/` |

Die Pfade legt das Programm fest – `mandant.yaml` darf `ausgabe`, `sicherung` und `import` nicht enthalten. So kann ein
Konfigurationsfehler nie auf die Daten einer anderen Firma zeigen, und eine vergessene Bedingung in einer Abfrage kann keine
fremden Daten liefern: Jede Firma hat ihre eigene Datei, eigene Zugänge, eigenes Audit-Protokoll, eigene Live-Ereignisse und
eigene Nutzungszähler.

**Einstellungen in der Oberfläche (P8b-05):** Der Inhaber ändert Firmendaten, Texte, Bewertung, Filter und Benachrichtigungen unter
„Einstellungen“ selbst. Das liegt in der Datenbank des Mandanten und geht `mandant.yaml` und `config.yaml` vor; „Grundwert“ hebt es auf.
Versandkonten, Adressen, Quellen und Fristen bleiben in den Dateien beim Betreiber.

**Einrichtungsassistent (P8b-06):** Fehlen einem Mandanten Firmen- oder Standortdaten, öffnet sich beim Login des Inhabers `/einrichtung`
(Firma, Standort, Eingang, Team). Er kann Schritte überspringen oder später fortsetzen; dann erinnert ein Hinweis auf der Ankaufsliste und in
der Handy-App. Sind die Angaben schon in `mandant.yaml` eingetragen, erscheint er nicht von selbst.

**Nicht geerbt** werden aus `config.yaml`: Ansprechpartner, Telefon, Ort und Postleitzahl (seit P8b-05: leer, bis der Mandant sie angibt; ohne
Postleitzahl keine Entfernungen), die Adresse (`app.oeffentliche_url`, `app.erlaubte_hosts`) und die Versandwege
WhatsApp und E-Mail (bleiben aus, bis der Mandant sie in `mandant.yaml` selbst einträgt) – sonst sendete ein Mandant über das
Konto der Hauptfirma. Alles andere (Bewertung, Suchen, Anschreiben-Vorlage …) gilt wie in `config.yaml`, solange `mandant.yaml`
nichts anderes sagt.

## Einrichten

```bash
python scout.py mandant anlegen firma-b --name "Firma B GmbH" --url https://firma-b.example.de
python scout.py --mandant firma-b nutzer einladen "Berta" --rolle inhaber   # Link: Berta setzt ihr Passwort selbst (F4)
python scout.py mandant liste
python scout.py mandant abgleich                # nach Änderungen von Hand: Kundenverzeichnis nachziehen (P8b-02)
python scout.py app --mandanten                 # alle Mandanten; Hostname wählt die Firma
python scout.py app --mandanten --lokal firma-b # zusätzlich über http://127.0.0.1:8765 (Rechner des Betreibers)
```

* Jeder Mandant braucht **einen eigenen Hostnamen** (z. B. Subdomain); der Reverse-Proxy leitet alle auf `127.0.0.1:8765`
  weiter und reicht den `Host`-Kopf unverändert durch. Doppelte Hostnamen verhindern den Start.
* Unbekannte Hostnamen erhalten 403, ohne dass die App den Inhalt liest oder Mandanten nennt. `127.0.0.1` ist im
  Mandantenbetrieb nur mit `--lokal KENNUNG` erreichbar.
* Anmeldungen gelten je Mandant: Ein Zugang von Firma A funktioniert bei Firma B nicht, ein Sitzungs-Cookie von A ist bei B
  wertlos.
* Alle Befehle wirken mit `--mandant KENNUNG` auf diesen Mandanten, z. B. `sichern`, `wiederherstellen`, `audit`, `nutzung`,
  `anfrage widerruf`, `standort anlegen`.
* **Kunden-Zugang (F4):** Die Einladung gibt einen Einmal-Link mit der Adresse des Mandanten aus (7 Tage gültig). Der Kunde legt dort
  sein Passwort selbst fest und ist angemeldet; weitere Mitarbeiter lädt er unter „Zugänge“ selbst ein. Dort trägt er auch seine
  Händlerzugänge bei mobile.de/AutoScout24 ein; das Passwort setzt der Betreiber als Umgebungsvariable
  `WMSCOUT_<KENNUNG>_MOBILEDE_PASSWORT` auf dem Server.
* Nutzung aller Mandanten eines Monats: `python scout.py mandant nutzung --monat 2026-10` (Grundlage für eine spätere,
  optionale Abrechnung; keine Preise).

## Kundenverzeichnis und neue Mandanten ohne Neustart (P8b-02)

`mandanten/plattform.sqlite` führt alle Kunden mit Status, Hostnamen, Tarif und Zustimmungen – keine Inserate, keine Verkäuferdaten. Beim
Start der App (und mit `mandant abgleich`) werden bestehende Ordner übernommen; die Ordner selbst bleiben unverändert.

* **Neuer Mandant:** `mandant anlegen` genügt, die laufende App bedient ihn beim ersten Aufruf seiner Adresse. Auch seine Auto-Suche
  beginnt erst dann. Eine schon vergebene Adresse oder Kennung lehnt der Befehl ab.
* **Ordner von Hand angelegt oder zurückgespielt:** `mandant abgleich` ausführen.
* **Adresse in `mandant.yaml` geändert:** `mandant abgleich` und App neu starten; bis dahin ist der Mandant nach dem Abgleich nicht erreichbar. Andere Einstellungen gelten wie bisher nach einem Neustart.
* **Status:** Bedient werden `aktiv` und `gesperrt` (nur lesen). Die App prüft jede Anfrage gegen das Verzeichnis, ein Wechsel wirkt sofort. Neue Kunden schaltet
  `registrierung freigeben` oder die Betreiber-Verwaltung frei (beides unten). Steht ein Kunde auf `anlage`, wurde das Anlegen abgebrochen: denselben Befehl wiederholen.
* **Verzeichnis kurz gesperrt oder verschwunden:** Offene Mandanten laufen mit der letzten Zuordnung weiter, neue öffnen erst danach.
* **Ordner entfernt:** Der Kunde bleibt im Verzeichnis (Zustimmungen), seine Adresse wird beim Abgleich frei, seine Kennung nicht.
  Wird die Adresse neu vergeben, landen Anfragen sofort beim neuen Kunden, nie beim alten.
* **Sichern:** `python scout.py sichern --alle-mandanten` sichert das Verzeichnis (nach `mandanten/_sicherungen/`) und jeden Mandanten.

## Kunden sperren und verwalten (P8b-07)

`python scout.py betrieb` startet die Betreiber-Verwaltung (Einrichtung: `docs/SERVERBETRIEB.md`, Abschnitt 15). Sie zeigt je Kunde Status, Tarif,
Zahl der Zugänge, Tag der letzten Anmeldung, Speicherbedarf und fünf Anzahlen des laufenden Monats – keine Inserate, Verkäufer oder Namen von
Mitarbeitern. Ankäufe, Verkäufe und Gebote eines Kunden zeigt sie bewusst nicht.

**Sperren** heißt „nur lesen“ und gilt ab der nächsten Anfrage:

| Bleibt möglich | Geht nicht |
|---|---|
| Anmelden, alle Seiten lesen, Passwort zurücksetzen | jede Änderung, neue Zugänge, Einladungen einlösen |
| Widerruf einer Einwilligung, fällige Daten löschen (DSGVO) | Suchlauf und Auto-Suche, Import |
| Ankaufsportal: Status abfragen und Anfrage löschen | Ankaufsportal: neue Anfragen und Fotos |

Der Kunde sieht einen Hinweis, bekommt aber keine Nachricht. Suchagenten-Mails werden weiter zugestellt und nach dem Entsperren eingelesen.
Ein gerade laufender Suchlauf wird noch beendet. Laufende Auktionen enden zu ihrer Zeit, obwohl niemand mehr bieten kann – vorher abwarten oder abbrechen lassen. Befehle auf dem Server (`scout.py --mandant …`) sind nicht gesperrt.

## Lebenszyklus: Test, Zahlung, Kündigung, Löschung (P8b-08, P8c-02)

| Status | Kunde kann | Weiter nach |
|---|---|---|
| `test` | alles | `aktiv` (Betreiber); nach Ablauf der Testzeit `gekuendigt` |
| `aktiv` | alles | `ueberfaellig`, `gesperrt` (Betreiber); nach einer Kündigung am Tag nach dem Vertragsende `gekuendigt` |
| `ueberfaellig` | alles, der Inhaber sieht einen Hinweis | `aktiv` („Zahlung ist da“); nach der Zahlungsfrist `gesperrt` |
| `gesperrt` | lesen, exportieren, kündigen | `aktiv` bzw. `test`, solange die Testzeit noch läuft |
| `gekuendigt` | lesen, exportieren | `aktiv` (Vertrag wieder aufgenommen); nach der Nur-Lesen-Zeit `geloescht`, nur durch den Betreiber |
| `geloescht` | nichts, Adresse nicht erreichbar | – |

Die Fristen stehen in `config.yaml → kunden`; ausgeliefert ist die Testzeit ausgeschaltet. Abgelaufene Fristen wendet
`python scout.py betrieb wartung` an (täglich per Timer oder mit dem Knopf in der Betreiber-Verwaltung). **Ohne Wartung endet keine Frist.**
Kunden von der Kommandozeile (`mandant anlegen`) beginnen als `aktiv` ohne Tarif.

**Kündigen** kann der Inhaber unter „Vertrag & Daten“ (`/konto`) mit der eingestellten Frist, der Betreiber zu jedem Tag ab heute. Bis zum
Vertragsende ändert sich nichts, bis dahin lässt sich die Kündigung zurücknehmen – die des Betreibers nur durch ihn. Die Nur-Lesen-Zeit beginnt mit der Wartung nach dem
Vertragsende: Lief sie verspätet, bekommt der Kunde trotzdem die volle Zeit für den Export.

**Exportieren** kann der Inhaber jederzeit, auch gesperrt oder gekündigt: ZIP mit allen Tabellen (JSON und CSV), Fotos, Dokumenten,
Anschreiben und abgelegten Mails. Nicht enthalten sind Passwörter, Sitzungen und Einmal-Links. Auf dem Server:
`python scout.py --mandant KENNUNG export ziel.zip`.

**Löschen** (`/betrieb` oder `betrieb loeschen KENNUNG --bestaetigt`), erst nach Ablauf der Nur-Lesen-Zeit:

* Entfernt werden Datenbank, Fotos, Dokumente, Importe und Sicherungen im Mandantenordner, die Registrierung mit E-Mail-Adresse, die Hostnamen
  und wartende Konto-Mails. War der Kunde registriert und sind Konto-Mails eingeschaltet, erhält er eine Bestätigung.
* Es bleiben Firmenname, Kennung, Zeitpunkte, Zustimmungen und Protokoll als Nachweis. Die Kennung wird nie wieder vergeben; ein
  zurückgespielter Ordner wird nicht bedient.
* **Kaufunterlagen (F10):** Hat der Kunde etwas gekauft und in der Nur-Lesen-Zeit keinen Export geladen, verweigert das Programm das Löschen, bis der
  Betreiber ausdrücklich bestätigt, dass die Unterlagen übergeben sind. Aufbewahren muss sie der Kunde.
* **Kopien** in `mandanten/_sicherungen/` (Kundenverzeichnis) und außer Haus verschwinden mit deren Rotation. Ältere Außer-Haus-Kopien selbst
  löschen.
* Bricht das Löschen ab (z. B. geöffnete Dateien unter Windows), ist der Kunde schon nicht mehr erreichbar. App neu starten und wiederholen.
  **App und Portal danach immer neu starten:** Bis dahin halten sie die gelöschte Datenbank offen.

## Neue Fassung von AGB oder AV-Vertrag (P8c-05)

Ändert der Betreiber einen der Texte, sieht der Inhaber nach der Anmeldung die neue Fassung und stimmt zu. Bis zum Datum `ab` kann er verschieben,
danach führt jede Hauptseite dorthin. „Vertrag & Daten“, Kündigung und Export bleiben offen, Mitarbeiter arbeiten normal weiter. Alle früheren
Zustimmungen stehen mit Fassung, Name und Zeit in `plattform.sqlite`. Von Hand angelegte Kunden ohne Online-Zustimmung werden nicht gefragt.

## Tarife und Kontingente (P8c-01)

`config.yaml → tarife` enthält **Platzhalter**, bis Namen und Mengen feststehen (F19). Gezählt werden aktive Zugänge ohne Händler, Standorte,
Verkaufsanfragen des Monats und Speicher ohne Sicherungen (alle zehn Minuten neu). Der Inhaber sieht den Verbrauch unter „Vertrag & Daten“ und ab
80 % einen Hinweis in der Ankaufsliste. Mit `hart: true` lässt sich bei 100 % nichts Neues mehr anlegen: Zugang, Standort, Verkaufsanfrage (auch
im Ankaufsportal), Besichtigung und Import, je nach Grenze. Lesen, Export und laufende Vorgänge gehen immer weiter. Kunden ohne Tarif haben keine
Grenzen. Der Betreiber setzt den Tarif in `/betrieb` oder mit `betrieb tarif KENNUNG --tarif NAME`.

## Registrierung neuer Kunden (P8b-03)

Kunden können sich selbst registrieren, sobald der Betreiber den Dienst einschaltet (`docs/SERVERBETRIEB.md` Abschnitt 14). Ablauf: Formular →
Link per Mail, bestätigt mit dem gewählten Passwort → `registrierung liste` → `registrierung freigeben NR` → Mandant `<kennung>.<kunden_domain>`
mit dem Kunden als Inhaber. Vor der Bestätigung entsteht kein Mandant; unbestätigte Anträge verfallen nach 24 Stunden.

* **Kennung:** aus dem Firmennamen abgeleitet, bei Gleichheit mit Zähler; mit `--kennung` frei wählbar. Reservierte Namen (`www`, `betrieb`,
  `verkaufen`, …; Liste `RESERVIERT` in `wmscout/plattform.py`) gelten auch für `mandant anlegen`. Bestehende Mandanten sind nicht betroffen.
* **Bekannte E-Mail-Adresse:** Das Formular antwortet wie sonst; nur der Inhaber der Adresse erfährt per Mail, dass es schon ein Konto gibt.

## Konto-Mails (P8b-01)

Die Plattform versendet Einladungen für alle Mandanten über einen Zugang (`config.yaml → konto_mails`, in `mandant.yaml` verboten).
Ist er eingerichtet, hat die Seite „Zugänge“ ein Feld „E-Mail“; ohne Adresse gibt der Inhaber den Link wie bisher selbst weiter.
Grenzen: `max_je_tag` (50) je Mandant, 5 Einladungen je Empfängeradresse in 24 Stunden. Einrichtung: `docs/SERVERBETRIEB.md`, Abschnitt 12.

## Suchagenten-Mails (P8a-01)

Alle Mandanten teilen ein Plattform-Postfach; jeder bekommt eine eigene Eingangsadresse `eingang+<kennung>.<suffix>@…`
(`python scout.py eingang adresse KENNUNG`). Abholen und je Mandant einlesen: `python scout.py eingang abholen --einlesen` bzw. der Timer
`wohnmobil-scout-eingang.timer`. Einrichtung: `docs/SERVERBETRIEB.md`, Abschnitt 11. `postfach` ist in `mandant.yaml` verboten.

In der App des Mandanten zeigt die Seite **„Eingang“** (`/eingang`, Knopf in der Ankaufsliste und auf der Statusseite, P8a-02/-04) die
Adresse mit Anleitung je Börse, „letzte Suchagent-Mail am …“, eine Warnung nach `postfach.warnung_tage` Tagen ohne Mail, nicht erkannte
Mails (z. B. den Bestätigungscode der Weiterleitung) und den Quellenstatus je Weg (Mail, Upload, API) für 7/30 Tage. Adresse anlegen:
Inhaber oder Mitarbeiter; neu erzeugen (alte sofort ungültig): nur der Inhaber. ADR-072.

## Grenzen und offene Punkte

* Ein Prozess bedient alle Mandanten; jeder Mandant hat eigene Sperre und eigene Verbindung, aber Threads und Live-Grenzen
  gelten je Mandant. Für viele Mandanten auf einem Rechner nicht ausgelegt (Pilot: wenige Firmen).
* Marktdaten (Suchläufe) holt jeder Mandant selbst – keine gemeinsame Marktdatenbasis. Auto-Suche je Mandant in `mandant.yaml`.
* Beim Start verhindert ein fehlerhafter Mandant (kaputte `mandant.yaml`, doppelte Adresse) weiterhin den Start aller; zur Laufzeit
  betrifft er nur sich selbst.
* Kein übergreifender Administrator in der Oberfläche; der Betreiber arbeitet über die Kommandozeile mit `--mandant`.
* **Mandant löschen:** nur über den Lebenszyklus (oben): kündigen, Nur-Lesen-Zeit abwarten, dann löscht der Betreiber mit Bestätigung.
  Automatisch löscht das Programm nie einen Mandanten.
* Bestehende Daten (`daten/`) werden nicht automatisch in einen Mandanten verschoben.
* **Aufbewahrungsfristen (F10):** gelten je Mandant (Abschnitt `datenschutz`, in `mandant.yaml` überschreibbar). Beim Start des
  Mandantenservers und nach Suchläufen je Mandant wie im Einzelplatz (ausgeliefert nur Bericht); auf einem Server täglich per Aufgabenplanung
  `python scout.py datenschutz --ausfuehren --bestaetigt --alle-mandanten --json` (je Mandant eigene Datenbank, Sicherung und Ordner;
  ein Fehler bei einem Mandanten hält die anderen nicht auf, Exit-Code 1).
