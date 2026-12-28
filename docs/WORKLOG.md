# Arbeitsprotokoll (WORKLOG)

Neueste Einträge oben. Vorlage und Regeln: Skill `scout-cycle` (`.claude/skills/scout-cycle/SKILL.md`).
Nur tatsächlich Erledigtes und tatsächlich ausgeführte Tests. Nicht Ausgeführtes heißt „nicht geprüft“, ein fehlender
Wert „–“.

---

## Großpaket D – P8c-03, P8c-04: Bezahlung und Rechnungen über Stripe (28.12.2026) · Status: REVIEW

- **Auftrag:** Betreiber: „Mit Stripe planen“ (Lastschrift, PayPal und Überweisung, ohne Klarna). Zweig vom Integrationszweig (nach PR #80).
- **Umsetzung:** `wmscout/zahlung.py`: Bezahlseite, Überweisung als Rechnung, Kundenportal, Rechnungsliste, geprüfte Meldungen (`POST /api/stripe`),
  Abgleich in der täglichen Wartung, `scout.py zahlung pruefen|abgleich|trennen`. Abschnitt „Zahlung und Rechnungen“ unter „Vertrag und Daten“, Stand und
  Auffälligkeiten in `/betrieb`. Plattform-Schema v5 (Tabelle `zahlungen`, Sperrgrund). Keine neue Abhängigkeit, ab Werk aus. ADR-083.
- **QA (qa-security-reviewer):** Ablehnung. Signatur, Rechte und Mandantentrennung ohne Befund. Behoben mit Tests: K1 bezahltes Abo wurde in drei
  Abläufen storniert; K2 vier Migrationstests erwarteten das alte Schema; H1 fehlerhafte Antwort hielt die Wartung an; H2 Überweisung hob eine
  Zahlungssperre ohne Zahlung auf; H3/H4 Rennen zwischen zwei Prozessen; H5 Abschalten ließ Abos weiterlaufen; M1–M6; N1, N2, N4–N9. N3 (bei Stripe
  storniertes Abo lässt den Kunden aktiv) ist so entschieden und dokumentiert. Kein zweiter QA-Durchgang.
- **Offen beim Betreiber:** Stripe-Konto, Tarife (F19), Prüfliste im Testmodus (SERVERBETRIEB Abschnitt 17), Steuerberater, Anwalt.
- **Nicht geprüft:** echtes Stripe (auch Testmodus), echte Zahlungen, Betrieb auf dem Server, Windows (CI).

---

## Großpaket C – Phase 8d: Skripte nur mit Kennzeichen, Schutz-Token je Anmeldung, Überwachung mit Alarm (28.12.2026) · Status: REVIEW

- **Auftrag:** Betreiber: „Nächstes Großpaket fertigstellen“ (Vorschlag: CSP, CSRF je Anmeldung, Überwachung mit Alarm). Zweig vom Integrationszweig
  (nach PR #79).
- **Umsetzung:** Einmal-Kennzeichen (Nonce) für alle Skripte und Style-Elemente, Inline-Handler entfernt; CSRF-Token aus der Sitzung abgeleitet;
  `wmscout/ueberwachung.py` mit `scout.py ueberwachung [--melden|--testmail]`, Timer (nicht eingeschaltet), Anzeige in `/betrieb`. Keine
  Migration, keine neue Abhängigkeit. ADR-082.
- **Im Klicktest gefunden und behoben:** `live.js` wird in der Ankaufsliste nachgeladen und wurde blockiert; Druckknopf im Vertragsentwurf ohne Funktion.
- **QA (qa-security-reviewer):** Freigabe mit Auflagen, CSP und CSRF ohne Befund. Alle Befunde zur Überwachung behoben: H1 falsche Entwarnung bei
  Ausfall der ganzen App oder gescheiterter Prüfung; H2 Dienst startete ohne Ordner `mandanten/` nicht; M1 volle Platte; M2 hängende App bei vielen
  Kunden; M3 Fehlalarm bei einem Aussetzer des Postfachs; M4 aufgegebene Mails galten als in Ordnung; M5 unerwartete Fehler; N1 Betrieb ohne
  bedienten Kunden. Kein zweiter QA-Durchgang.
- **Nicht geprüft:** echter Server mit systemd und Timer, echter Mailversand, Safari/Firefox, Windows (CI).

---

## Großpaket B – P8c-05, P8c-06, Zwei-Faktor-Anmeldung: Zustimmung, Hinweise, 2FA (28.12.2026) · Status: REVIEW

- **Auftrag:** Betreiber: „Ja, starte mit Großpaket B“ (einschließlich der Zwei-Faktor-Anmeldung aus Phase 8d). Zweig vom Integrationszweig (nach PR #78).
- **Umsetzung:** Erneute Zustimmung des Inhabers bei neuer Fassung von AGB oder AV-Vertrag, mit optionalem Datum `ab` zum Verschieben (`zustimmung.py`,
  Seite `/zustimmung`, Nachweise unter „Vertrag & Daten“, Anzeige in `/betrieb`). Hinweise zu Schätzung, Steuer und Quellen (`vorlagen/hinweise.html`).
  Zwei-Faktor-Anmeldung für Inhaber mit QR-Code und Notfallcodes (`zwei_faktor.py`, Schema v27, `scout.py nutzer zwei-faktor-aus`). Neue
  Abhängigkeit `segno`. ADR-081. Ausgeliefert: Zustimmung wirkt erst mit `texte_geprueft: true`, zweiter Faktor freiwillig.
- **QA (qa-security-reviewer):** Freigabe mit Auflagen, nichts Kritisches. Behoben: H1 gesperrte und beendete Kunden kamen nicht mehr zum Lesen; H2 die
  Handy-App sprang mitten in einer Eingabe zur Zustimmung; M1 der Service Worker speicherte die Zustimmungsseite als App; M2 ein späterer Text wurde
  zu früh erzwungen; M3 Anmeldung genau beim Einschalten; N1 Bremse beim Einschalten; N2 Sonderzeichen im Code ergaben Fehler 500. N3 (Wortlaut
  alter Fassungen wird nicht gespeichert): Der Betreiber bewahrt jede Datei auf, Hinweis in `config.yaml` und Betriebsdoku. Kein zweiter QA-Durchgang.
- **Nicht geprüft:** echte Authenticator-App (QR-Code mit OpenCV zurückgelesen, Codes nach RFC 6238), Safari/iOS, rechtliche Wirkung der Texte, Windows (CI).

---

## Großpaket A – P8b-08, P8c-01, P8c-02: vom Test bis zur Löschung (27.12.2026) · Status: REVIEW

- **Auftrag:** Betreiber: „Großpaket A fertigstellen“ (damit Phase 8c für diese Pakete freigegeben). Zweig vom Integrationszweig (nach PR #77).
- **Umsetzung:** Lebenszyklus mit festen Übergängen und Fristen (`lebenszyklus.py`, Verzeichnis v4 additiv, Sicherung vorher), Kündigung durch Inhaber
  oder Betreiber, tägliche Wartung, Löschen nur durch den Betreiber; Datenexport als ZIP (`export.py`), Auskunft nach Art. 15 (`auskunft.py`), Seite
  „Vertrag & Daten“ (`/konto`); Tarife mit Hinweis bei 80 % und 100 % und schaltbarer harter Grenze (`tarife.py`, Platzhalter). Betreiber-Seite,
  Kommandozeile und Timer-Vorlage ergänzt. Ausgeliefert: Testzeit aus, harte Grenze aus, kein Standardtarif, Timer nicht eingeschaltet. ADR-080.
- **QA (qa-security-reviewer):** Freigabe mit Auflagen, nichts Kritisches. Behoben: H1 der Kunde konnte die Kündigung des Betreibers zurücknehmen;
  H2 die Auskunft enthielt Preisanpassungen und interne Vermerke der Besichtigung (jetzt Positivliste); H3 die Löschsperre übersah ältere Käufe
  ohne Ankaufsvorgang; H4 ein Export vor der Nur-Lesen-Zeit hob sie auf; M1 Rücknahme während der Wartung; M2 Passwort-Mails überlebten die
  Löschung; N1/N2 Rückfragen in der Betreiber-Seite. M3 nicht im Code gelöst: Eine laufende App hält die gelöschte Datenbank bis zum Neustart
  offen – Oberfläche, Kommandozeile und Doku weisen darauf hin. Kein zweiter QA-Durchgang.
- **Nicht geprüft:** Timer auf einem Server, echter Mailversand, sehr große Exporte und langsame Leitungen hinter Caddy, rechtliche Richtigkeit von Auskunft und Fristen, Windows (CI).

---

## P8b-07 – Betreiber-Verwaltung (27.12.2026) · Status: REVIEW

- **Auftrag:** Betreiber: „Ja, starte mit P8b-07“. Zweig vom Integrationszweig (nach PR #76).
- **Umsetzung:** eigener Dienst `scout.py betrieb` (127.0.0.1:8785, sonst nur Tailscale) mit eigenen Zugängen; Kundenliste mit Status und Anzahlen,
  Registrierungen freischalten und ablehnen, Kunden sperren („nur lesen“) und entsperren, Protokoll jeder Aktion; dieselben Befehle auf der
  Kommandozeile. `plattform.sqlite` v3 (additiv: `betreiber`, `protokoll`, Sicherung vor der Migration). Die Sperre gilt auch für Auto-Suche,
  Mail-Import und Ankaufsportal. ADR-079.
- **QA (qa-security-reviewer):** Freigabe mit Auflagen, nichts Kritisches oder Hohes. Behoben: M1 schon begonnene Anfragen schrieben nach der
  Sperre noch; M2 nach einem Neustart mit gestörtem Verzeichnis war die Sperre offen; M3 Portalsperre jetzt über HTTP getestet; M4 Hinweis statt
  Formular im gesperrten Portal; N2 eingelöste Einladung zählt als Anmeldung; N3 keine Serverpfade in Meldungen; N4 Sperre nicht ohne Anmeldung
  abfragbar; N5 Bremse nach Erfolg zurückgesetzt; N7 Migration verdrängt keine Sicherungen; N8 ungültige Zeichen. Dokumentiert: N1 Auktionen
  enden trotz Sperre; N6 alte Prozesse beachten die Sperre nicht. Kein zweiter QA-Durchgang.
- **Nicht geprüft:** echtes Tailscale (serve, funnel), systemd-Dienst auf einem Server, Laufzeit mit vielen Kunden oder großen Fotoordnern,
  Offline-Entwürfe der Handy-App während einer Sperre auf einem Gerät, Windows (CI).

---

## P8b-06 – Einrichtungsassistent beim ersten Login (27.12.2026) · Status: REVIEW

- **Auftrag:** Betreiber: „Arbeite bitte das nächste Arbeitspaket aus“. Zweig vom Integrationszweig (nach PR #75).
- **Umsetzung:** Seite `/einrichtung` (nur Inhaber) mit Firma, Standort, Eingang und Team; `wmscout/assistent.py`, `POST /api/einrichtung`,
  Umleitung beim Öffnen der App für Mandanten ohne Kontaktdaten, Hinweis auf Ankaufsliste und Handy-Startseite, Link unter „Einstellungen“.
  Keine Migration. ADR-078.
- **QA (qa-security-reviewer):** Freigabe mit Auflagen, nichts Kritisches. Behoben: M1 vollständige Mandanten und weitere Inhaber wurden nach
  freiwilligem Öffnen umgeleitet; M2 Einladungslinks gingen ohne Warnung verloren; M3 „Später fortsetzen“ verwarf Eingaben ohne Rückfrage; M4 ein
  Fehler in der Mail-Ablage versperrte den Weg in die App; N1/N2 Rückkehr zur Ausgangsseite samt Direktlink; N3 Rückfrage bei fehlenden
  Angaben; N4 nur aktive Zugänge zählen; N5 Fokus; N6 verständlicher Hinweis ohne Postfach; N7 Gliederung. Kein zweiter QA-Durchgang.
- **Nicht geprüft:** Screenreader, Safari/iOS, Firefox, installierte Handy-App auf einem Gerät, HTTPS hinter einem Proxy, Windows (CI).

---

## P8b-05 – Einstellungen in der Oberfläche (27.12.2026) · Status: REVIEW

- **Auftrag:** Betreiber: „Arbeite das nächste Arbeitspaket p8b komplett aus“. Zweig vom Integrationszweig (nach PR #74).
- **Umsetzung:** Seite `/einstellungen` (nur Inhaber) für Firmendaten, Anschreiben, Filter, Bewertung, Kosten, Benachrichtigungen;
  `wmscout/firmeneinstellungen.py`, Tabelle `einstellungen` (Schema v26, Sicherung vorher), eigene Anschreiben mit Vorschau und Positivliste,
  Wirkung sofort in App, Portal und Kommandozeile, ein Audit-Eintrag je Einstellung ohne Wert. ADR-077.
- **QA (qa-security-reviewer):** Freigabe mit Auflagen. Behoben: B1 (kritisch) Mandanten hätten Mailadresse und Telefonnummern der Hauptfirma
  gesehen; B2 der Postfach-Import bewertete ohne die Einstellungen; B3 eigene Texte konnten einen gesperrten Betrag nennen, „None“ schreiben oder
  ein nie genanntes Angebot behaupten; B4 nicht darstellbare Zeichen legten die Liste lahm; B5 Länge des fertigen Texts unbegrenzt; B6 Wert im
  Protokoll; B7 Widerspruch nach Änderung der Datei; B8 unverständliche Meldungen. Kein zweiter QA-Durchgang.
- **Verhaltensänderung:** Mandanten erben Ansprechpartner, Telefon, Ort und Postleitzahl der Hauptfirma nicht mehr; sie müssen eigene eintragen.
- **Nicht geprüft:** echter Mail- und WhatsApp-Versand, Portal und App unter gleichzeitiger Last, Windows (CI).

---

## P8b-04 – Passwort vergessen (27.12.2026) · Status: REVIEW

- **Auftrag:** Betreiber: „Ja, starte mit P8b-04“. Zweig vom Integrationszweig; P8b-03 (PR #73) nach dessen Merge eingearbeitet.
- **Umsetzung:** Seite `/passwort` (Link anfordern, neues Passwort setzen), E-Mail-Adresse je Zugang (Schema v25, Sicherung vorher; Pflege unter
  „Zugänge“, bei der Einladung per Mail oder mit `scout.py nutzer email`), Tabelle `passwort_links`, Audit-Einträge. `einstellungen` aus P8b-05
  wird damit Schema v26. ADR-076.
- **QA (qa-security-reviewer):** Freigabe mit Auflagen, nichts Kritisches oder Hohes. Behoben: M1 eine laufende Anmeldung mit dem alten Passwort
  überlebte das Zurücksetzen (Ablauf bestand schon vorher); M2 Dritte konnten die Funktion für eine Adresse einen Tag blockieren; N1 Links
  galten nach Sperren und Entsperren wieder; N2 Zeitunterschied bei lange gesperrter Datenbank; N3 Proxy-Hinweis in der Anleitung. Kein zweiter
  QA-Durchgang.
- **Nach dem Merge von P8b-03:** Die bestätigte Adresse des registrierten Inhabers wird bei der Freischaltung übernommen (nicht durch QA geprüft).
- **Nicht geprüft:** echter Mailanbieter, Windows (CI).

---

## P8b-03 – Registrierung neuer Kunden (27.12.2026) · Status: REVIEW

- **Auftrag:** Betreiber: „Ja starte mit dem nächsten Arbeitspaket“.
- **Umsetzung:** `wmscout/registrierung.py` (Antrag, Bestätigung, Freischaltung), `wmscout/web/registrierung.py` (Prozess `scout.py plattform`),
  Seiten `vorlagen/plattform_*.html`, drei neue Konto-Mails, Plattform-Datenbank Schema 2 (Tabelle `registrierungen`, Sicherung vorher),
  reservierte Kennungen, CLI `registrierung liste|freigeben|ablehnen`, `config.yaml → plattform` (aus), systemd-Vorlage, Caddy-Blöcke,
  Anleitung (`docs/SERVERBETRIEB.md` Abschnitt 14). ADR-075.
- **Eigener Fund:** Ein Zeilenumbruch im Firmennamen hätte über den Kommentarkopf der `mandant.yaml` eigene Einstellungen erzeugt.
- **QA (qa-security-reviewer):** Freigabe mit Auflagen, nichts Kritisches oder Hohes. Behoben: M1 gelöschte Angaben blieben in freien Seiten
  der Datenbank; M2 höchstens fünf Betreiberhinweise am Tag; M3 IPv6 umging die Grenze je IP, viele Anträge verdrängten die Mail zur
  Freischaltung; M4 ein Absender konnte eine fremde Adresse sperren; N1 Surrogate im Passwort ergaben 500; N2 vergebener Hostname
  blockierte die Freischaltung; N3 abgelehnte Wunschkennung blieb stehen; N8b falscher Fotoordner; ein Test ohne Prüfwirkung. **Nicht geändert,**
  in ADR-075 begründet: N4 Zeitunterschied, N5 Zertifikatslisten, N6 Frist für unentschiedene Anträge, N7 gleichzeitiges Ablehnen. N8a: Der
  Anmeldename kann bei Punkten leicht abweichen („Dr.Müller“ → „Dr. Müller“), die Mail nennt ihn. Kein zweiter QA-Durchgang.
- **Tests:** `tests/test_registrierung.py`, Klicktest im Browser – siehe TEST-REPORT.
- **Nicht geprüft:** Mailanbieter, Domain, Caddy mit On-Demand-TLS, systemd auf einem Server, Windows (CI).

---

## P8b-02 – Kundenverzeichnis und Mandanten zur Laufzeit (26.12.2026) · Status: REVIEW

- **Auftrag:** Betreiber: „Ja, starte mit P8b-02“.
- **Umsetzung:** `wmscout/plattform.py` (`mandanten/plattform.sqlite`: Kunden, Status, Tarif, Hostnamen, Zustimmungen; Abgleich mit den Ordnern,
  Anlegen, eigenes Schema mit Sicherung), `app.Mandantenwahl` (Prüfung je Anfrage, Öffnen beim ersten Aufruf), CLI `mandant abgleich` und
  `sichern --alle-mandanten`, Anleitung für mehrere Mandanten (`docs/SERVERBETRIEB.md` Abschnitt 13). ADR-074.
- **Eigener Fund:** Der Abgleich las die Ordner vor der Schreibsperre – ein gleichzeitig angelegter Mandant verlor seine Adresse.
- **QA (qa-security-reviewer):** **Ablehnung** des ersten Stands. Behoben: K1 neu vergebene Adresse landete bis zum Neustart beim alten
  Mandanten; H1 halbe `mandant.yaml` verhinderte den Start aller; H2 abgebrochenes Anlegen oder leere Datei schaltete Kunden frei; H3 ein
  fehlerhafter Mandant blockierte das Anlegen anderer; M1 Handler und Verbindung blieben nach Fehlern offen; M2 Kundenname im Suchlauf anderer
  Mandanten; M3 Großbuchstaben in der Adresse; M4 Fehler der Auto-Suche; N1 Traceback bei kaputtem YAML; N2 Wartezeit bei gesperrter Datenbank
  (0,3 s statt 5 s). Kein zweiter QA-Durchgang.
- **Tests:** `tests/test_plattform.py` (29) – siehe TEST-REPORT.
- **Nicht geprüft:** Windows (CI), systemd-Ergänzungen und Rückspielen des Verzeichnisses auf einem Server, viele gleichzeitig geöffnete Mandanten.

---

## P8b-01 – Konto-Mails (25.12.2026) · Status: REVIEW

- **Auftrag:** Betreiber: „Arbeite das nächste Arbeitspaket aus“ – auf die Frage, ob Phase 8b beginnen soll.
- **Umsetzung:** `wmscout/kontomail.py` (Vorlagen, Warteschlange `daten/konto-mails.sqlite`, SMTP nur über TLS, Wiederholung, Versand-Thread
  der App), `vorlagen/konto_mails/`, `config.yaml → konto_mails` (aus), CLI `scout.py kontomail status|senden|test`, optionales E-Mail-Feld
  bei „Team-Zugang einladen“, Anleitung mit SPF/DKIM/DMARC (`docs/SERVERBETRIEB.md` Abschnitt 12). ADR-073.
- **QA (qa-security-reviewer):** Freigabe mit Auflagen, nichts Kritisches oder Hohes. Behoben: M1 Doppelversand bei gesperrter
  Warteschlange, unbegrenzte Versuche ohne Ergebnis; M2 Adresse und Link blieben nach dem Ausschalten liegen; M3 gesperrte Warteschlange
  hielt die App bis zu 5 s an (jetzt 0,5 s je Zugriff); M4 fehlende Zugangsdaten kaum erkennbar; N1–N6 (vorübergehend abgelehnter Empfänger,
  erneute Einladung ersetzt offene Mail, Unicode-Punkte, Umlaut im Passwort, Kodierung, Grenze je Art). Kein zweiter QA-Durchgang.
- **Tests:** `tests/test_kontomail.py` (33) – siehe TEST-REPORT.
- **Nicht geprüft:** echter Mailanbieter (F17 offen), Zustellung, SPF/DKIM/DMARC, `systemd-run`-Befehl, Feld im Browser, Windows (CI).

---

## P8a-02 / P8a-04 – Seite „Eingang“ und Quellenstatus je Kunde (23.12.2026) · Status: REVIEW

- **Auftrag:** Betreiber 23.12.2026: „Arbeite bitte das nächste große Arbeitspaket aus und erstelle einen PR auf Github“ – Rest von Phase 8a
  (P8a-03 bleibt BLOCKED).
- **Umsetzung:** `wmscout/eingang/einrichtung.py` (Stand, Warnung, nicht erkannte Mails, Quellenstatus je Weg, Anleitungen); App:
  `/eingang`, `/api/eingang`, `POST /api/eingang/adresse` (anlegen: Inhaber/Mitarbeiter; neu erzeugen: nur Inhaber mit Bestätigung);
  `vorlagen/eingang.html`, Links in Ankaufsliste und Statusseite; `postfach.abholen` vermerkt „letzte Mail“ je Mandant
  (`daten/eingang-stand.json`); Audit für Lesen der Seite; Auslöser „Plattform-Postfach“ im Laufprotokoll; `postfach.warnung_tage`. ADR-072.
- **QA (qa-security-reviewer):** Freigabe mit Auflagen, keine kritischen Befunde. Behoben: M1 präparierte HTML-Mails blockierten die Seite
  unter der Datenbanksperre (jetzt 64 kB je Mail, linearer Skript-Filter, Laufzeittest), M2 fehlgeschlagene Läufe zählten als Eingang
  (jetzt getrennt, eigener Hinweis), N1 Schreibfehler → verständliche 500-Meldung, N2 Stand auch nach Abbruch vermerkt, N3 dokumentiert;
  ergänzte Tests: Händlerzugang per HTTP 403, CSRF, große Datei, Ziel ohne Mandantenordner.
- **Tests:** `tests/test_eingang_einrichtung.py` (14) – siehe TEST-REPORT.
- **Nicht geprüft:** echtes Postfach, Darstellung im Browser (Kopieren, Bestätigungsdialog), Anleitungstexte gegen die aktuellen
  Oberflächen der Börsen und Mailanbieter, Windows-Lauf (erst in der CI).

---

## P8a-01 – Mail-Eingang über gemeinsames Plattform-Postfach (14.12.2026) · Status: REVIEW

- **Auftrag:** Phase 8a nach den Entscheidungen des Betreibers vom 14.12.2026 (F3 gemeinsames Postfach).
- **Umsetzung:** `wmscout/eingang/postfach.py` – IMAP über TLS, Zugang aus `SCOUT_POSTFACH_BENUTZER/PASSWORT`; Adresse je Mandant
  `eingang+<kennung>.<suffix>@…`, Suffix 80 Bit in `mandanten/<k>/daten/eingang.json` (600); Zuordnung nur bei Kennung und Suffix;
  Ablage als `.eml` in `import/email/` (bekannter Absender), `nicht_erkannt/` bzw. `fehlerhaft/` des Mandanten, sonst Quarantäne der
  Plattform (14 Tage). CLI `scout.py eingang adresse|abholen [--einlesen] [--json]`, `config.yaml → postfach` (aus), `postfach` in
  `mandant.yaml` verboten, systemd-Vorlagen `wohnmobil-scout-eingang.service/.timer` (aus). ADR-071.
- **QA (qa-security-reviewer):** Freigabe mit Auflagen, keine kritischen Befunde. Behoben: Q1 liegen gebliebene Mails blockierten bei
  `max_mails` andere Mandanten, Q2 unerwartete Ausnahme brach den Lauf ab, Q3 zu große Mails wurden ohne Ablage gelöscht (bleiben jetzt im
  Postfach), Q5 Abnahmetext angepasst, Q6 `--einlesen` liest alle Mandanten mit Mails im Eingang, Q7 Docstring, Q8 Adresse vorab geprüft
  und Suffix exklusiv angelegt, Q9 Dubletten in der Quarantäne. Q4 (fälschbarer Absender) als Restrisiko in ADR-071 dokumentiert.
- **Tests:** `tests/test_postfach.py` (Fake-IMAP) – siehe TEST-REPORT.
- **Nicht geprüft:** echtes Postfach (IONOS: Zustellung von Plus-Adressen, Zustellköpfe), TLS-Verbindung, Timer im Betrieb, Einlesen
  parallel zur laufenden App.

---

## P8-E – Entscheidungen Phase 8 und Erstfassung Rechtstexte (14.12.2026) · Status: REVIEW

- **Auftrag:** Betreiber 14.12.2026: „F15 beides, F3 gemeinsames Postfach, F16 noch keine Domain – würde es aber voraussichtlich über
  IONOS einrichten, F18: Paypal, Klarna und Überweisung. F19: später festlegen. F20 am Anfang Freischaltung durch mich, F21: erstelle hier
  eine Erstfassung, die ich dann prüfen lasse“.
- **Erledigt:** Entscheidungstabelle in `docs/PHASE8-SAAS.md` (Entscheidung + Folgen je Frage), ROADMAP Phase 8 (P8a-01 nur noch für den
  Betrieb von der Domain abhängig, P8c-03 wartet auf Anbieterwahl/Konto, P8c-05 IN_PROGRESS), Nachtrag zu ADR-070.
- **F21:** Erstfassungen in `docs/recht/`: `AGB-ENTWURF.md` (B2B, Freischaltung durch Betreiber, Datenzugang nur über Kundenwege,
  Schätzungen/§25a keine Beratung, Export/Löschung), `AV-VERTRAG-ENTWURF.md` (Art. 28 mit Anlage 1 Datenarten und Fristen aus
  `config.yaml → datenschutz`, Anlage 2 TOM aus Code und Betriebsdoku, Anlage 3 Unterauftragsverarbeiter mit Platzhaltern),
  `DATENSCHUTZ-PLATTFORM-ENTWURF.md`, `README.md` mit Platzhaltern und Fragen an die anwaltliche Prüfung. Alle als ENTWURF, keine
  Rechtsberatung, Firmendaten als Platzhalter.
- **Abgeglichen mit dem Code:** scrypt-Hash (`wmscout/team.py`), Cookie `HttpOnly; SameSite=Lax`, `Secure` hinter HTTPS, 30 Tage
  (`wmscout/web/api.py`), Leerlauf 72 h, Fristen 6/12 Monate, 30 Tage, 24 Monate, 10 Jahre (`config.yaml`), Sicherungen `behalten: 10`,
  Caddy-Protokoll 14 Tage mit gekürzter IP (`docs/SERVERBETRIEB.md`).
- **Tests:** `tests/test_projekt.py` 18 passed; ruff grün. Inhaltliche/rechtliche Richtigkeit: **nicht geprüft** (Anwalt).
- **Offen:** Anbieterwahl Zahlung (Klarna im B2B-Abo prüfen), Domain/Postfach bei IONOS (Plus-Adressen prüfen), F17, F19.

---

## CI-W1 – Windows-Testsuite hing seit PR #61 (20.11.2026) · Status: REVIEW

- **Auftrag:** Betreiber 20.11.2026: Arbeit aus der vorigen Sitzung fortsetzen (Windows-Diagnose aus PR #65).
- **Befund:** Seit PR #61 blieb der Windows-Pytest-Job in jedem Lauf stehen, bis GitHub ihn abbrach – ohne Protokoll (404). Weder der
  Hänger-Wächter (faulthandler) noch Zeitgrenzen am Schritt oder `timeout` im Schritt griffen: Der Runner selbst stand.
- **Eingrenzung:** Windows-Suite in 6 Teilläufen (5 grün in 2–4 Minuten), dann der hängende Teil je Datei ein Job: nur
  `tests/test_datei_upload.py` blieb stehen. Lokal und ohne Netz nach außen lief alles grün (Spitze 260 MB Speicher).
- **Ursache:** `test_ungueltige_uebertragung_und_groesse` hatte `"a" * 6_666_672` als Parameter ohne `ids=` – die Test-ID war 6,7 MB
  lang. pytest schreibt sie in `PYTEST_CURRENT_TEST` (unter Windows höchstens 32767 Zeichen) und mit `-v` als eine Protokollzeile; mit
  `-v` blieb so auch der Linux-Runner stehen. Wie genau der Windows-Runner daran erstickt, ist nicht weiter untersucht.
- **Geänderte Dateien:** `tests/test_datei_upload.py` (`ids=`), `tests/conftest.py` (Sperre gegen Test-IDs über 1000 Zeichen,
  Hänger- und Speicher-Wächter aus der Diagnose), `.github/workflows/tests.yml` (Stand des Integrationszweigs plus
  `timeout-minutes: 45` für Tests und Windows-Start), `.gitignore`.
- **Review-Ergebnis:** nicht von der QA geprüft.

## P7-01b-N – Nachkorrektur Fristen nach Anonymisierung (20.11.2026) · Status: REVIEW

- **Auftrag:** Betreiber 20.11.2026: „Kannst du die offenen Punkte bitte noch klären vom letzten PR“ (PR #63: QA-Korrekturen nicht nachgeprüft).
- **Anlass:** QA-Nachprüfung der in PR #63 gemergten Korrekturen: B2 bestätigt behoben, B1 nur teilweise – drei neue Befunde.
- **Geänderte Dateien:** `wmscout/datenrechte.py`, `wmscout/datenbank.py` (`_ohne_personendaten`), `tests/test_restpunkte.py`.
- **Korrekturen:**
  - **N1 (hoch):** Neu-Einlesen der Details verwarf den gespeicherten Stand des Anschreibentexts → beim nächsten Anonymisieren blieben
    Name und Telefonnummer dauerhaft stehen. Jetzt bleiben `anonymisiert_anschreiben_laenge`/`_hash` beim Neu-Einlesen erhalten.
  - **N2 (mittel):** Ersetzter (statt ergänzter) Anschreibentext: Prüfsumme des bereinigten Stands; passt der Anfang nicht mehr, wird der
    Text beim erneuten Anonymisieren geleert statt gekürzt.
  - **N3 (mittel):** Besichtigung vor dem Anonymisieren angelegt, danach abgeschlossen: maßgeblich ist jetzt die letzte Änderung.
- **Tests:** siehe TEST-REPORT; die drei neuen Tests scheitern am alten Code.
- **Review-Ergebnis:** Korrektur der QA-Nachprüfung; nicht erneut von der QA geprüft.

## P8 – Planung Phase 8 „vom Pilot zum SaaS“ bis 8c (19.11.2026) · Status: DONE (PR #62 gemergt)

- **Auftrag:** Betreiber 19.11.2026: „Arbeite Phase 8 aus bis 8c“ (nach der Frage, was für ein SaaS-fertiges Werkzeug fehlt).
- **Verantwortlicher Agent:** Orchestrator (Planung im Stil von `scout-architect`).
- **Vorab:** Integrationszweig per Fast-Forward auf `main` (226dbdc) gebracht – er lag 16 Commits zurück (PR #60, #61 gingen nach `main`).
- **Geänderte Dateien:** `docs/PHASE8-SAAS.md` (neu), `docs/ROADMAP.md` (Phase 8, P7-04 DONE), `docs/DECISIONS.md` (ADR-070), dieser Eintrag.
- **Ergebnis:** 18 Arbeitspakete (8a: 4, 8b: 8, 8c: 6) mit Abnahmekriterien, Abhängigkeiten und Betreiber-Entscheidungen F15–F21;
  P8a-03 und P8c-03/04 BLOCKED bis Freigabe bzw. Anbieterwahl. Kein Code geändert.
- **Tests:** `pytest tests/test_projekt.py` (Dokumentstruktur), `ruff check .` – siehe TEST-REPORT.
- **Review-Ergebnis:** nicht von Architekt/QA geprüft (reine Planung).
- **Nächster sinnvoller Schritt:** Entscheidungen F15, F3, F16 treffen; Pilot mit 1–2 Kunden; dann Freigabe für 8a.

## P7-01b, P7-04b, P7-05 – Phase-7-Restpunkte (19.11.2026) · Status: DONE (PR #63 gemergt)

- **Auftrag:** Betreiber 19.11.2026: „Überprüfe die Tests und stelle den Rest von der Phase komplett ab“ → Rückfrage: Phase 7 fertigstellen.
- **Verantwortlicher Agent:** Orchestrator (im Stil von `scout-data-engineer` / `windows-bootstrap`); QA `qa-security-reviewer`.
- **Geänderte Dateien:** `wmscout/datenrechte.py`, `scout.py` (`protokoll_handler`), `wmscout/web/api.py` (Fehlermeldung), `betrieb/systemd/*.service`,
  `requirements.txt`, `requirements-dev.txt`; Tests `test_restpunkte.py` (neu), `test_serverbetrieb.py` (genauere Prüfung); Doku ROADMAP,
  DATENRECHTE, SERVERBETRIEB.
- **Implementierte Funktionen:**
  - **P7-01b:** Nach dem Anonymisieren angelegte Besichtigungen und eingetragene Kontakttexte machen ein Inserat wieder fällig – erst
    wenn auch sie älter als die Frist sind. Erneutes Anonymisieren leert die seither eingetragenen Kontakttexte und kürzt den
    Anschreibentext auf den Stand der letzten Anonymisierung (dort hängt Nachfassen an).
  - **P7-04b:** `SCOUT_PROTOKOLL_NUR_KONSOLE=1` (in allen Units gesetzt) → Dienste schreiben nur ins Systemprotokoll, keine gemeinsame `scout.log`.
  - **P7-05:** `soupsieve` 3.0.3 → 4.1.2 (CVE-2026-126190), nur dieses Paket in beiden Lock-Dateien (`uv pip compile --upgrade-package`).
- **Review-Ergebnis:** QA **Ablehnung** (B1 hoch: erneutes Anonymisieren entfernte neue Kontakttexte nicht; B2 hoch: neue Auslöser ohne
  Frist → heute abgeschlossene Besichtigung sofort bereinigt). Korrekturrunde: B1, B2, B4, B5 behoben; B3 (`>=`) ausprobiert und bewusst
  verworfen – im selben Moment Entstandenes ist schon bereinigt und hätte das Inserat dauerhaft fällig gehalten (bestehender Reimport-Test).
  Korrekturen nicht erneut von der QA geprüft.
- **Nächster sinnvoller Schritt:** PR prüfen; danach ist Phase 7 abgeschlossen.

## CampRCrawlR – Import bis Vertragsentwurf (08.11.2026) · Status: REVIEW

- **Auftrag:** Benutzerfeedback `CampRCrawlR_.txt`, übernommener Codex-Auftrag, beigefügte Repo-ZIP und ausdrücklicher
  Folgeauftrag, den nach dem Nutzungslimit verbliebenen Rest fertigzustellen. Alle sieben benannten Pakete autorisiert.
- **Stand:** Ausgang `92bc20b`, eigener Zweig `claude/camprcrawlr-haendlerablauf`. ZIP mit Checkout verglichen;
  Verbesserungen gezielt integriert. Bereits vorhandene Zeilenendungsänderungen in `app.bat`, `installieren.bat`,
  `lauf.bat` erhalten und vom neuen Commit ausgeschlossen. Keine Kundenkonfiguration überschrieben.
- **Arbeitsweise:** Drei Fachagenten mit geladenen Projektrollen für Parser/Quellen, Bewertung/Daten und Upload/API.
  Getrennte Dateien im bestehenden Cloud-Checkout gemäß Onboarding-Vorgabe, keine zusätzlichen Worktrees.
  Gegenseitige Reviews lieferten Preiscontainer-, Upload-Race- und Aufbewahrungsbefunde. Nach dem Kontingentabbruch
  hat der Orchestrator die Integration, letzten Korrekturen und erneute Prüfung abgeschlossen;
  ein vollständiges unabhängiges Schlussreview ist nicht behauptet.
- **Implementiert:** Robuste manuelle Imports und Anbieterbelege, isolierte Quellenfehler, gemeinsame nachvollziehbare
  Sortierung, Browser-Uploads mit CSV-Zuordnung, zentraler Suchknopf und Radius/Profile, Tagesübersicht,
  Feldbestätigungen getrennt von Originalen, Konflikte/Rücknahme, serverseitige Vertragsvorbereitung vor Kaufabschluss.
  Schema 24 ist ergänzend; vorgeschaltete Sicherung, Idempotenz, Altbestand und Wiederherstellung werden getestet.
  Die bestehende Ausstattungserkennung und wirtschaftlichen Bewertungsformeln wurden weiterverwendet.
- **Betrieb:** Neuer `kundenstart.bat`/`kundenstart.ps1` mit Python-3.13-Erkennung, optionaler offizieller winget-Installation,
  lokaler `.venv`, `RemoteSigned` nur für den Prozess, keiner dauerhaften PATH-Änderung und `-NurEinrichten`.
  README, ROADMAP, Kunden-/Update-Anleitung und detaillierte [Abnahme](CAMPRCRAWLR-ABNAHME.md) aktualisiert.
- **Geänderte Dateien:** Schwerpunkt `wmscout/quellen/kleinanzeigen/`, `importer.py`, `eingang/`, `bewertung/`,
  `feldbestaetigungen.py`, `migrationen.py`, `datenrechte.py`, `web/api.py`, `web/static/`, `vorlagen/`;
  neue Regressionen `test_quellen_p0_robust.py`, `test_ankauf_sortierung.py`, `test_feldbestaetigungen.py`,
  `test_datei_upload.py`, `test_haendler_ablauf.py`, `tests/browser/`; CI und Dokumentation.
- **Tests:** Vollsuite, Ruff, gezielte Regression, HTTP-Gesamtablauf und echter Chromium;
  abschließend **2.776 bestanden, 1 übersprungen** (alle vier Gruppen; ein Lasttest durch Wiederholung der betroffenen
  Gruppe ohne Parallelbetrieb bestätigt), Ruff und Browser grün. Genaue Befehle und Ergebnisse in [TEST-REPORT.md](TEST-REPORT.md).
  Der systemd-Laufzeitpfad ist hier nicht beschreibbar;
  genau dieser Umgebungsausfall wird als Skip ausgewiesen. Kein Fehler wird pauschal ignoriert.
- **Review-Ergebnis:** Die benannten Befunde sind behoben und lokal regressionsgeprüft. ROADMAP bleibt REVIEW,
  weil Remote-CI, native Windows-/winget-Ausführung, aktuelle reale Plattformdateien und Kundenabnahme ausstehen.
- **Grenzen:** Kleinanzeigen-Livecrawler bleibt gesperrt. Kein neuer AutoScout24-Import ohne belegtes Format;
  keine Verkäufernachrichten, Kaufzusagen, Umgehungen oder externen Deployment-Aktionen.
- **Cloud-Einrichtung:** Laufende Umgebung und Browserwerkzeuge funktionieren. Speicherung von `install_script`
  und `start_skill` erneut mit `INVALID_ARGUMENT` abgelehnt; lokale Ersatzanweisungen unter
  `/workspace/cloud-setup/wohnmobil/`. Keine erfolgreiche Veröffentlichung oder Wiederherstellung einer neuen Cloud-Aufgabe behauptet.
- **Übergabe:** Nachvollziehbarer Arbeitszweig und Quellcode-ZIP ohne Kundendaten. Kein Push/PR und kein Merge in dieser Sitzung.
- **Nächster sinnvoller Schritt:** Branch-CI ausführen und die dokumentierte praktische Abnahme mit Datenkopie auf dem Kundenrechner.

---

## P7-04 – Serverbetrieb vorbereitet (02.11.2026) · Status: REVIEW

- **Auftrag:** Betreiber 02.11.2026: „Stelle bitte alles soweit fertig“ (Phase 7) – vorbereiten, nichts ausführen (Regel 13).
- **Verantwortlicher Agent:** Orchestrator (im Stil von `windows-bootstrap`); QA `qa-security-reviewer`.
- **Geänderte Dateien:** `docs/SERVERBETRIEB.md` (neu), `betrieb/` (neu: systemd-Dienste für App, Portal, Sicherung, Aufbewahrungsfristen
  mit Timern; `Caddyfile`; `logrotate-caddy-portal`; `umgebung.beispiel`; `config.local.beispiel.yaml`), `wmscout/web/api.py` (`GET /gesund`);
  Tests `test_serverbetrieb.py` (neu); Doku ADR-069, README, PILOTBETRIEB (Verweis), ROADMAP (P7-04 REVIEW, P7-04b).
- **Implementierte Funktionen:** siehe ADR-069 – Schritt-für-Schritt-Anleitung (Debian 13, Dienstbenutzer, Caddy für das Portal, Tailscale
  fürs Team, Sicherung, Überwachung, Updates), gehärtete Dienste, Geheimnisse nur in der Umgebungsdatei, Health-Check ohne Daten.
- **Tests:** siehe TEST-REPORT.
- **Review-Ergebnis:** QA **Freigabe mit Auflagen** (keine kritischen Befunde). Korrekturrunde: B1 (hoch: Befehle als root → Datenbank
  nicht mehr beschreibbar), B2–B9 behoben; B10 als P7-04b ins Backlog. Korrekturen nicht erneut von der QA geprüft.
- **Betreiber:** Server mieten, Domain/DNS, AV-Vertrag, Tailscale, Sicherung außer Haus, Freischaltung des Portals und des Fristen-Timers.
- **Nächster sinnvoller Schritt:** Phase 7 ist damit vorbereitet; Inbetriebnahme durch den Betreiber.

## P7-03 – Öffentliches Ankaufsportal (B4) (02.11.2026) · Status: DONE (PR #58 gemergt)

- **Auftrag:** Betreiber 02.11.2026: „Stelle bitte alles soweit fertig“ (Phase 7, B4 aus der Antwort zur Verkaufsplattform).
- **Verantwortlicher Agent:** Orchestrator (Umsetzung im Stil von `scout-ui-engineer` und `source-integrations`); QA `qa-security-reviewer`.
- **Geänderte Dateien:** `wmscout/web/portal.py` (neu), `scout.py` (`portal`), `config.yaml` (Abschnitt `portal`, aus), `vorlagen/verkaufen.html`
  (Portal-Variante), `vorlagen/portal_*.html` (neu: Kopf, Fuß, Seitenkopf, Status, Impressum, Datenschutz), `wmscout/verkauf.py` (`_text`);
  Tests `test_portal.py` (neu); Doku ADR-068, DATENRECHTE, README.
- **Implementierte Funktionen:** siehe ADR-068 – eigener Prozess nur mit Formular, Statusseite (Stand, „Meine Daten löschen“), Impressum,
  Datenschutz; signierte Status-/Upload-Links ohne Schemaänderung; Spamschutz ohne Fremddienste; Start nur mit Freigabe und vollständiger
  Konfiguration. Keine automatische Nachricht an Verkäufer.
- **Tests:** siehe TEST-REPORT.
- **Review-Ergebnis:** QA **Freigabe mit Auflagen** (keine kritischen Befunde). Korrekturrunde: B1 (hoch: Rollback außerhalb der Sperre),
  B2–B10 behoben; B11 (fehlende `docs/SERVERBETRIEB.md`) kommt mit P7-04. Korrekturen nicht erneut von der QA geprüft.
- **Betreiber:** Impressum/Datenschutz/Einwilligung rechtlich prüfen lassen, Server und Domain (P7-04), Freischaltung `portal → aktiv`.
- **Nächster sinnvoller Schritt:** P7-04 Serverbetrieb.
## P7-02 – Verkaufsanfragen im Dashboard (02.11.2026) · Status: DONE (PR #57 gemergt)

- **Auftrag:** Betreiber 02.11.2026: „Stelle bitte alles soweit fertig“ (Phase 7 „Inbetriebnahme vorbereiten“).
- **Verantwortlicher Agent:** Orchestrator (Umsetzung im Stil von `scout-ui-engineer`); QA `qa-security-reviewer`.
- **Geänderte Dateien:** `wmscout/bewertung/meldungen.py` (Art „Verkaufsanfrage“), `wmscout/verkauf.py` (`offene_kurz`), `wmscout/web/api.py`
  (`offene_anfragen`, `/api/meldungen`, Startseite), `wmscout/ausgabe.py`, `vorlagen/report.html` (Kachel, Link „öffnen“), `wmscout/kennzahlen.py`
  und `vorlagen/kennzahlen.html` (Anfragen-Trichter), `wmscout/web/static/mobil.js`, `sw.js` (Version 24); Tests `test_anfragen_dashboard.py`
  (neu); Doku ADR-067, README.
- **Implementierte Funktionen:** siehe ADR-067 – Meldung je eingegangener Anfrage (ohne Personendaten, dringend nach 24 h, Link zur
  Anfrage), Kachel „Verkaufsanfragen offen“, Anfragen-Trichter in den Kennzahlen. Keine Schemaänderung.
- **Tests:** siehe TEST-REPORT.
- **Review-Ergebnis:** QA **Freigabe mit Auflagen** (keine kritischen Befunde). Korrekturrunde: B4 (schlanke Abfrage ohne Verkäuferdaten),
  B5 (`//`-Links), B6 (Ankauf zählt als Angebot), B7 (fristgelöschte/widerrufene Anfragen), B8 (Quellenbezeichnung), B9 (Konstante) behoben.
  Korrekturen nicht erneut von der QA geprüft.
- **Nächster sinnvoller Schritt:** P7-03 Öffentliches Ankaufsportal.

## P7-01 – Nacharbeiten aus Phase 5/6 (02.11.2026) · Status: DONE (PR #56 gemergt)

- **Auftrag:** Betreiber 02.11.2026: „Stelle bitte alles soweit fertig“ – Phase 7 (ADR-066), erstes Paket.
- **Verantwortlicher Agent:** Orchestrator; QA `qa-security-reviewer`.
- **Geänderte Dateien:** `wmscout/bewertung/auswertung.py`, `wmscout/verhandlung.py` (`zusammen`), `wmscout/preisverlauf.py`
  (`verlaeufe(ids)`), `wmscout/ausgabe.py`, `vorlagen/report.html`, `vorlagen/kennzahlen.html`, `wmscout/audit.py`, `wmscout/web/api.py`,
  `wmscout/datenrechte.py`, `wmscout/web/static/mobil.js`, `sw.js` (Version 24); Tests `test_nacharbeiten.py` (neu), `test_kennzahlen.py`;
  Doku ADR-066, ROADMAP (Phase 7, P5-06b/P6-0xb DONE, P6-05 DONE, P7-01b), README.
- **Implementierte Funktionen:** siehe ADR-066 Nr. 2–4.
- **Tests:** siehe TEST-REPORT.
- **Review-Ergebnis:** QA **Ablehnung** (B1 kritisch: `test_kennzahlen.py` rot nach Textänderung; B2/B3 hoch: Fahrzeug doppelt bzw. gekauftes
  Fahrzeug über die Dublette wieder offen) – B1–B5, B7, B8 behoben, B6 → P7-01b, B9 beim Commit beachtet, B10 diese Einträge. Korrekturen nicht
  erneut von der QA geprüft.
- **Nächster sinnvoller Schritt:** P7-02 (Anfragen im Dashboard).

## P6-05 – Kennzahlen-Ansicht (02.11.2026) · Status: DONE (PR #55 gemergt)

- **Auftrag:** Betreiber 02.11.2026: „Entwickle P6-05 fertig“.
- **Verantwortlicher Agent:** Orchestrator (Umsetzung im Stil von `scout-ui-engineer` und `scout-data-engineer`); QA `qa-security-reviewer`.
- **Geänderte Dateien:** `wmscout/kennzahlen.py` (neu), `vorlagen/kennzahlen.html` (neu), `wmscout/web/api.py` (`/kennzahlen`,
  `/api/kennzahlen`), `vorlagen/report.html`, `vorlagen/status.html`, `vorlagen/abdeckung.html` (Links), `wmscout/web/static/mobil.js`
  (Link), `sw.js` (Version 23); Tests `test_kennzahlen.py` (neu); Doku ADR-065, ARCHITECTURE, ROADMAP (P6-04 DONE, P6-05 REVIEW, Kennzahlen,
  P6-05b), README.
- **Implementierte Funktionen:** siehe ADR-065 – eine Seite mit allen Kennzahlen der ROADMAP (7/30/90 Tage): Eingang (aus der Abdeckung),
  Bewertungslage, Ankaufstrichter je Fahrzeug mit Quoten und Median-Antwortzeit ab 5 Fällen; ohne Preise und Personendaten. Keine
  Schemaänderung.
- **Tests:** siehe TEST-REPORT.
- **Review-Ergebnis:** QA **Freigabe mit Auflagen** (keine kritischen Befunde). Korrekturrunde: B1 (hoch: stornierter Ankauf zählte als
  gekauft), B2 (Trichter je Fahrzeug), B3 (Anteile unter 5 Fällen als „n von m“), B4 (Verkäufer statt Kontakte), B6 (abgebrochene
  Besichtigungen) behoben; B5 diese Einträge; B7 beim Commit beachtet; B8 und der Rechte-HTTP-Test als P6-05b ins Backlog. Korrekturen nicht
  erneut von der QA geprüft.
- **Nächster sinnvoller Schritt:** Phase 6 ist damit inhaltlich abgeschlossen; nächste Hauptphase nach Freigabe des Betreibers.

## P6-04 – Meldungen im Dashboard: Antwort fällig, Besichtigung, Nachfassen, Preissenkung, neu (02.11.2026) · Status: DONE (PR #54 gemergt)

- **Auftrag:** Betreiber 02.11.2026: „P6-04 fertigstellen“.
- **Verantwortlicher Agent:** Orchestrator (Umsetzung im Stil von `scout-ui-engineer`); QA `qa-security-reviewer`.
- **Geänderte Dateien:** `wmscout/bewertung/meldungen.py` (neu), `wmscout/bewertung/auswertung.py` (`nachfass_grund(beantwortet=…)`),
  `wmscout/web/api.py` (`/api/meldungen`), `wmscout/ausgabe.py`, `vorlagen/report.html`, `wmscout/web/static/mobil.js`, `mobil.css`,
  `sw.js` (Version 22); Tests `test_meldungen.py` (neu); Doku ADR-064, ROADMAP (P6-03 DONE, P6-04 REVIEW), README.
- **Implementierte Funktionen:** siehe ADR-064 – Meldungsliste im Dashboard (aufklappbar, „ungelesen“ markiert, „alle gelesen“, „öffnen“)
  und auf der Handy-Startseite; kein „seit n Tagen keine Antwort“ mehr, wenn eine Antwort eingetragen ist. Keine Schemaänderung.
- **Klicktest-Fund behoben:** „alle gelesen“ ließ Meldungen mit Zeitpunkt in der Zukunft (Besichtigung morgen) ungelesen.
- **Tests:** siehe TEST-REPORT.
- **Review-Ergebnis:** QA **Freigabe mit Auflagen**. Korrekturrunde: B1 (hoch: Termin mit Zeitzone → Startseite 500), B2 (hoch: „alle
  gelesen“ bei Zukunftszeitpunkten – schon nach dem Klicktest behoben, zusätzlich Zeitpunkt der Preissenkung), B3 (Serverzeit statt
  Geräteuhr), B4 (Notiz nach der Antwort erledigt „Antwort fällig“), B5 (Vortag nicht „morgen“), B6 (beantwortet unabhängig von der Stufe),
  B7 (fehlender Fahrzeugname) behoben; B8 beim Commit beachtet; B9 diese Einträge. Korrekturen nicht erneut von der QA geprüft.
- **Nächster sinnvoller Schritt:** P6-05 (Kennzahlen-Ansicht) – nach Freigabe.

## P6-03 – Kontaktstatus, Verhandlungsnotizen und Besichtigungsstatus im Dashboard (01.11.2026) · Status: DONE (PR #53 gemergt)

- **Auftrag:** Betreiber 01.11.2026: „P6-03 fertigstellen“.
- **Verantwortlicher Agent:** Orchestrator (Umsetzung im Stil von `scout-ui-engineer` und `scout-data-engineer`); QA `qa-security-reviewer`.
- **Geänderte Dateien:** `wmscout/verhandlung.py` (neu), `wmscout/migrationen.py` (v23 `verhandlung`), `wmscout/datenrechte.py`,
  `wmscout/bewertung/auswertung.py`, `wmscout/web/api.py`, `wmscout/ausgabe.py`, `vorlagen/report.html`, `wmscout/web/static/mobil.js`,
  `mobil.css`, `sw.js` (Version 21); Tests `test_verhandlung.py` (neu), `test_deal_score.py` (Migrationserwartung bis zur aktuellen Version);
  Doku ADR-063, ARCHITECTURE, DATENRECHTE, ROADMAP (P6-02 DONE, P6-03 REVIEW, P6-03b), README.
- **Implementierte Funktionen:** siehe ADR-063 – Antworten des Verkäufers und Verhandlungsnotizen von Hand eintragen (Desktop und Handy,
  nichts wird gesendet, kein Statuswechsel); Kontaktlage je Inserat (Text kopiert, wartet seit n Tagen, Antwort erhalten, Besichtigung mit
  Termin); Desktop-Bereich „Ankauf in Arbeit“, Abzeichen auf den Karten, Verlauf im Fenster. Schema v23 additiv mit Sicherung.
- **Eigener Fund:** Das CSS enthielt `{#ankauf-arbeit` – Jinja las es als Kommentaranfang und verschluckte die Vorlage bis zum nächsten `#}`
  (`AMPEL` undefiniert). Leerzeichen eingefügt, Test prüft das CSS auf `{#`.
- **Tests:** siehe TEST-REPORT.
- **Review-Ergebnis:** QA **Freigabe mit Auflagen** (keine kritischen Befunde). Korrekturrunde: B1 (hoch: abgesagte/gekaufte Inserate
  weiter als „wartet“ im Dashboard), B2 (nach Anonymisierung neue Texte nie wieder fällig), B3 (Volltexte in Listen und Gerätespeicher),
  B4 (wirkungslose Escape-Prüfung), B8 (Auszüge im statischen Bericht), B9 (Doppelklick) behoben; B5/B6 als P6-03b ins Backlog, B7
  angenommen (ADR-063). Korrekturen nicht erneut von der QA geprüft.
- **Nächster sinnvoller Schritt:** P6-04 (Benachrichtigungen im Dashboard: neu, Preissenkung, Antwort fällig) – nach Freigabe.

## P6-02 – Dublettengruppen und Preisverläufe in der Ankaufsliste (01.11.2026) · Status: DONE (PR #52 gemergt)

- **Auftrag:** Betreiber 01.11.2026: „Starte P6-02“.
- **Verantwortlicher Agent:** Orchestrator (Umsetzung im Stil von `scout-ui-engineer`); QA `qa-security-reviewer`.
- **Geänderte Dateien:** `wmscout/bewertung/gruppen.py` (neu), `wmscout/preisverlauf.py` (`verlaeufe`, `kurz`; Datenbank nur für Typen),
  `wmscout/bewertung/auswertung.py`, `wmscout/web/api.py`, `wmscout/ausgabe.py`, `vorlagen/report.html`, `wmscout/web/static/mobil.js`,
  `mobil.css`, `sw.js` (Version 20); Tests `test_gruppen_preise.py` (neu), `test_dubletten_oberflaeche.py` (Handy zeigt die Gruppe aus den
  Fahrzeugdaten); Doku ADR-062, ROADMAP (P6-01 DONE, P6-02 REVIEW, P6-02b), README.
- **Implementierte Funktionen:** siehe ADR-062 – Abzeichen „⧉ n Inserate“, „gleiches Fahrzeug nur einmal“ (Desktop, Handy, API `einmal`),
  Fenster „Gleiches Fahrzeug“ mit Quelle, Preis, Status, bestätigt/vermutet, Fahrzeugstatus und Wechsel zum Mitglied; Preiszeile auf der
  Karte, Preisverlauf-Tabelle im Detail. Keine Schemaänderung.
- **Klicktest-Fund behoben:** Der Wechsel zu einem anderen Inserat der Gruppe ließ das Fenster leer (verzögertes `close`-Ereignis nach
  `dlg.close()`); betraf auch den bestehenden Knopf „Details“ der Entscheidungsbox – beide öffnen jetzt ohne Schließen.
- **Tests:** siehe TEST-REPORT.
- **Review-Ergebnis:** QA **Freigabe mit Auflagen**. Korrekturrunde: B1 (hoch: Gruppen über Heuristik-Ketten hinweg trotz „verschieden“)
  – jetzt eine Stufe wie ADR-040 und Auswahl „nur einmal“ nur gegen gezeigte Karten; B2 (Arbeit nie versteckt), B3 (abgesagt/uninteressant
  keine Arbeit), B5 (Fahrzeugstatus wieder sichtbar), B6 (Handy-Link nur bei http/https) behoben; B4/B7 als P6-02b ins Backlog; B8 beim
  Commit beachtet. Fehlende Tests ergänzt (Kette mit „verschieden“, zwei Mitglieder mit Arbeit, `verlaeufe` = `preisverlauf` je Quelle
  und Altbestand). Korrekturen nicht erneut von der QA geprüft.
- **Nebenbei behoben:** `test_aufbewahrung.py::test_anfrage_wieder_faellig_und_auktion_und_storno` lief am 01.11.2026 ab (fester
  Zeitpunkt im Test, auch auf dem Integrationszweig rot) – Testdaten relativ zum Löscheintrag, Fachcode unverändert.
- **Nächster sinnvoller Schritt:** P6-03 (Kontaktstatus, Verhandlungsnotizen, Besichtigungsstatus im Dashboard) – nach Freigabe.

## P6-01 – Kombinierte Ankaufsliste: alle Quellen, Deal-Score-Sortierung, Risikofaktoren (31.10.2026) · Status: DONE (PR #51 gemergt)

- **Auftrag:** Betreiber 31.10.2026: „Starte P6-01“ (Freigabe Phase 6, erstes Paket).
- **Verantwortlicher Agent:** Orchestrator (Umsetzung im Stil von `scout-ui-engineer`); QA `qa-security-reviewer`.
- **Geänderte Dateien:** `wmscout/bewertung/risikofaktoren.py` (neu), `wmscout/bewertung/auswertung.py`, `wmscout/domaene.py`,
  `wmscout/web/api.py`, `wmscout/ausgabe.py`, `vorlagen/report.html`, `wmscout/web/static/mobil.js`, `mobil.css`, `sw.js` (Version 19);
  Tests `test_liste.py` (neu); Doku ADR-061, ROADMAP, README.
- **Implementierte Funktionen:** siehe ADR-061 – Quelle als Abzeichen und Filter (Desktop, Handy, API `quelle`), API und Handy-App nach
  Deal-Score sortiert, Liste „Top-Deals“ und Deal-Score-Abzeichen in der Handy-App, Risikofaktoren (Karte: bis zu drei, Detail: alle).
  Keine Schemaänderung.
- **Tests:** siehe TEST-REPORT.
- **Review-Ergebnis:** QA **Freigabe mit Auflagen** (keine kritischen Befunde). Korrekturrunde: B1 (unvollständige Strukturen ohne
  Ausnahme), B2 (keine doppelten Warnungen auf der Karte: Mängel, Verfügbarkeit, Ausland, Anbieter nur im Detail, Feld `karte`), B3
  (verkauft/offline und gewerblich als Risikofaktor), B4 (Entfernung gerundet), B5 (Kommentar) behoben; B6 Quellenliste der Handy-App per
  Test an `domaene.PLATTFORM_TEXT` gebunden; B7 beim Commit beachtet; B8 diese Einträge. Fehlende Tests teilweise ergänzt (Grenzwert 400 km,
  genau ein Faktor je Fall, Sortierung auch für „bereit“, Escaping im Desktop). Korrekturen nicht erneut von der QA geprüft.
- **Beobachtet, nicht Teil des Pakets:** Im ersten Handy-Klicktest einmal „Cannot read properties of null (reading 'team')“ – Wechsel auf
  `#/liste/…` unmittelbar nach dem Login, bevor `/api/ich` geladen war (bestehender Code); im zweiten Lauf nicht aufgetreten. Als Backlog-Punkt notiert.
- **Nächster sinnvoller Schritt:** P6-02 (Dublettengruppen und Preisverläufe anzeigen) – nach Freigabe.

## P5-07 – Deal-Score 0–100 und Bewertungsverlauf (30.10.2026) · Status: DONE (PR #50 gemergt)

- **Auftrag:** Betreiber 30.10.2026: „Stelle P5-07 fertig“ (nach der Erklärung des Pakets; Vorschlag Gewichte 40/20/15/10/10/5, Ampel
  bleibt, Schwelle 70 übernommen).
- **Verantwortlicher Agent:** Orchestrator (Umsetzung im Stil von `acquisition-analyst` und `scout-data-engineer`); QA `qa-security-reviewer`.
- **Geänderte Dateien:** `wmscout/bewertung/deal_score.py` und `wmscout/bewertungsverlauf.py` (neu), `wmscout/bewertung/auswertung.py`,
  `wmscout/migrationen.py` (v22), `wmscout/ausgabe.py`, `wmscout/app.py`, `wmscout/web/api.py`, `scout.py`, `vorlagen/report.html`,
  `config.yaml`; Tests `test_deal_score.py` (neu), `test_neuigkeiten.py` (CSV-Reihenfolge); Doku ADR-060, ARCHITECTURE, ROADMAP, README.
- **Implementierte Funktionen:** siehe ADR-060. Schema v22 (additiv: `bewertungen`, Sicherung vor der Migration).
- **Tests:** siehe TEST-REPORT.
- **Review-Ergebnis:** QA **Ablehnung** (keine kritischen Befunde) wegen B1–B4 (hoch: Ausland, unsichere Bewertung und „vermutlich
  offline“/„reserviert“ wurden Top-Deal; Inserate in Bearbeitung verloren ihren Score) – behoben; B5–B11 behoben, B12 beim Commit
  beachtet, B13 begründet (ADR-060 Nr. 5). Regressionstests ergänzt; Korrekturen nicht erneut von der QA geprüft.
- **Nächster sinnvoller Schritt:** Phase 6 (Ankaufs-Dashboard) – neue Hauptphase, Freigabe des Betreibers nötig.

## F10 / P1-14c – Aufbewahrungsfristen, vorbereitet für den Server (27.10.2026) · Status: DONE (PR #48 gemergt)

- **Auftrag:** Betreiber 27.10.2026: „F10 Aufbewahrungsfristen nach DSGVO etablieren und vorbereiten für spätere Serveranbindung.“
- **Verantwortlicher Agent:** Orchestrator (Umsetzung im Stil von `scout-data-engineer`); QA `qa-security-reviewer`; Doku Orchestrator.
- **Geänderte Dateien:** `wmscout/aufbewahrung.py` (neu), `wmscout/datenrechte.py`, `wmscout/verkauf.py`, `wmscout/datenbank.py`,
  `wmscout/eingang/seiten.py`, `wmscout/web/api.py`, `scout.py`, `config.yaml`, `vorlagen/status.html`; Tests `test_aufbewahrung.py` (neu),
  `conftest.py` (Import- und Sicherungsordner der Tests im Temp-Ordner), `test_email_betrieb.py`; Doku ADR-058, `docs/DATENRECHTE.md`,
  `docs/MANDANTEN.md`, `docs/PILOTBETRIEB.md`, ROADMAP (P1-14c), README.
- **Implementierte Funktionen:** siehe ADR-058. Keine Schemaänderung.
- **Tests:** siehe TEST-REPORT.
- **Review-Ergebnis:** QA **Ablehnung** wegen B1 (kritisch: Sicherung vor jedem Fristlauf über die allgemeine Rotation verdrängte manuelle
  Vollsicherungen und Migrationssicherungen) und B2 (kritisch: Kommandozeilen-Tests legten Sicherungen im Projektordner an) – beide behoben;
  B3–B10 behoben (u. a. ausgeliefert `nur_bericht` mit Bericht auf der Statusseite, B4); B11 beim Commit beachtet. Die von Tests angelegten
  Dateien im Arbeitsbaum wurden entfernt. Regressionstests ergänzt; Korrekturen nicht erneut von der QA geprüft.
- **Betreiberfragen:** Fristen (6/12 Monate, 30 Tage, 24 Monate, 10 Jahre) bestätigen bzw. mit Datenschutzbeauftragtem/Steuerberatung
  abstimmen; nach Prüfung des ersten Berichts `automatisch: ja` setzen.
- **Nächster sinnvoller Schritt:** F4 (Händlerzugänge der Kunden, einfacher Login).
## F4 / P2-08a – Kunden-Zugänge: Einladungslink und Händlerzugänge mobile.de/AutoScout24 (27.10.2026) · Status: DONE (PR #49 gemergt)

- **Auftrag:** Betreiber 27.10.2026: „F4 Kunden sind als Händler registriert (soll vorbereitet sein zum Einpflegen und einfachen Login
  für Kunden der fertigen Software. Test wird dann durchgeführt.“
- **Verantwortlicher Agent:** Orchestrator (Umsetzung im Stil von `source-integrations` und `scout-ui-engineer`); QA `qa-security-reviewer`.
- **Geänderte Dateien:** `wmscout/migrationen.py` (v21), `wmscout/team.py`, `wmscout/zugaenge.py` (neu), `wmscout/quellen/api_rahmen.py`
  (`versuche`), `wmscout/web/api.py`, `wmscout/audit.py`, `scout.py`, `vorlagen/einladung.html` und `vorlagen/zugaenge.html` (neu),
  `vorlagen/report.html`; Tests `test_zugaenge.py` (neu); Doku ADR-059, `docs/SOURCES.md`, `docs/DATENRECHTE.md`, `docs/MANDANTEN.md`,
  ROADMAP (P2-08, P2-08a), README.
- **Implementierte Funktionen:** siehe ADR-059. Schema v21 (additiv: `einladungen`, `plattform_zugaenge`; Sicherung vor der Migration).
- **Tests:** siehe TEST-REPORT.
- **Review-Ergebnis:** QA „Freigabe mit Auflagen“ – B1–B3 (hoch), B4–B6, B8, B10 behoben, B7 dokumentiert, B9 beim Commit beachtet.
  Regressionstests ergänzt; Korrekturen nicht erneut von der QA geprüft.
- **Betreiberfragen:** Verbindungstest gegen mobile.de freigeben (eine Suchanfrage, Inhalte verworfen)? Sollen Kunden ihr Passwort später
  selbst in der App eintragen können (dann verschlüsselte Ablage mit Server-Schlüssel – neue Abhängigkeit)?
- **Nächster sinnvoller Schritt:** Test mit echtem API-Account durch den Betreiber; danach P2-08 (Adapter) bzw. P5-07.
## P5-06 – Abholung: Auto ab Besigheim oder Bahn ab Stuttgart Hbf (27.10.2026) · Status: DONE (PR #47 gemergt)

- **Auftrag:** Betreiber 27.10.2026: „P5-06 ausarbeiten – ausgehend von Besigheim 74534 (mit dem Auto) oder von Stuttgart HBF mit dem
  Zug (berechne hier ungefähre Ticketpreise mit dem ICE und Reisezeit mit öffentlichen Verkehrsmitteln). Die Werte aus P5-05 sollen
  erstmal so beibehalten werden. … F6/F7 Vorschlag bestätigen.“ Besigheim hat die PLZ 74354 (74534 gibt es nicht) – verwendet 74354.
  P5-05-Werte unverändert; F6/F7 in der ROADMAP als bestätigt eingetragen, F4/F10 mit der Antwort des Betreibers (eigene Pakete).
- **Verantwortlicher Agent:** Orchestrator (Umsetzung im Stil von `acquisition-analyst`); QA `qa-security-reviewer`; Doku Orchestrator.
- **Geänderte Dateien:** `wmscout/bewertung/rechner.py`, `bewertung/kalkulation.py` (E6), `wmscout/deal.py`, `wmscout/web/api.py`,
  `wmscout/ausgabe.py` (Filter `stunden`), `config.yaml` (Firmensitz 74354, `rechner.kosten.abholung`), `vorlagen/report.html`; Tests
  `test_abholung.py` (neu), `test_bewertung.py` (alte Formel ohne Abschnitt), `test_risiko.py` (Rechenstand numerisch),
  `test_anschreiben.py`, `test_ausland.py`, `test_suchgebiete.py` (Firmensitz Besigheim); Doku ADR-057, `docs/RECHNER-ANALYSE.md` (S6),
  ROADMAP (P5-06 REVIEW, F4/F6/F7/F10), README.
- **Implementierte Funktionen:** siehe ADR-057. Keine Schemaänderung, keine Netzabrufe.
- **Tests:** siehe TEST-REPORT.
- **Review-Ergebnis:** QA „Freigabe mit Auflagen“. B1 (hoch: Firmensitz eines Mandanten weit weg von Stuttgart Hbf → Bahn zu billig)
  → Bahn entfällt ab 80 km Abstand mit Hinweis; B2 (mittel: zwei genaue Entfernungen in gespeicherten Kalkulationen verrieten die PLZ)
  → auf 10 km gerundet; B3 (mittel: NaN, Tippfehler, unbekannte Bahnhofs-PLZ still) → verständliche Fehler; B4 „Nahverkehrsticket“ unter
  50 km; B5 „60 Min.“ behoben; B6 km mit Tausenderpunkt; B7 .venv-Link nicht committet; B8 Doku-Änderungen F4/F6/F7/F10 im PR genannt;
  B9 Handy-Ansicht ohne Abholvarianten → Backlog. Regressionstests ergänzt; Korrekturen nicht erneut von der QA geprüft.
- **Betreiberfragen (vorbelegt, in `config.yaml` änderbar):** Stundensatz 25 €/h, Übergabe 1 Std., Übernachtung 90 € ab 10 Std. je
  Person, PKW 0,30 €/km, Wohnmobil 0,25 €/km, ICE grob 0,30 €/km (12–160 €).
- **Nächster sinnvoller Schritt:** F10 Aufbewahrungsfristen, danach F4 Händlerzugänge der Kunden (vom Betreiber am 27.10.2026 beauftragt).

## P5-05 – Ausstattung, Mängel und Kostenrisiken; Spannen auf 100 € (25.10.2026) · Status: DONE (PR #45 gemergt)

- **Auftrag:** Betreiber 25.10.2026 nach dem Merge von PR #44: „1. Spannen sollen nur auf 100er gerundet werden. 2. Was ist mit der
  Händlerobergrenze gemeint? … Arbeite im Anschluss den nächsten Punkt p5-05 komplett aus.“ Zu 2 erklärt: Die Obergrenze betrifft nur den
  eigenen geplanten Wiederverkaufspreis in der Bewertung; Gebote im Händlerportal und in Auktionen sind dadurch nicht begrenzt (geprüft:
  `auktion.gebot_abgeben` kennt nur Mindestgebot und Höchstbetrag).
- **Verantwortlicher Agent:** Orchestrator (Umsetzung im Stil von `acquisition-analyst`); QA `qa-security-reviewer`; Doku Orchestrator.
- **Geänderte Dateien:** `wmscout/bewertung/rechner.py`, `bewertung/anschreiben.py`, `bewertung/kalkulation.py` (E5), `bewertung/kalibrierung.py`, `bewertung/ergebnis.py`,
  `wmscout/ankauf.py`, `config.yaml`, `vorlagen/report.html`; Tests `test_risiko.py` (neu), `test_spannen.py`, `test_preisarten.py`,
  `test_kalibrierung.py`, `test_vergleichsauswahl.py`; Doku ADR-056 (+ Hinweis in ADR-054), `docs/RECHNER-ANALYSE.md`, ROADMAP (P5-04 DONE, P5-05 REVIEW), README.
- **Implementierte Funktionen:** siehe ADR-056. Keine Schemaänderung.
- **Tests:** siehe TEST-REPORT.
- **Review-Ergebnis:** QA „Freigabe mit Auflagen“ (nein bis B1). B1 (hoch: „Zylinderkopfdichtung neu“ galt als Motorschaden −15 %) →
  nur bei defekt/kaputt/durch; B2 (Schwere und Mängelrisiko erst nach der Deckelung – mehrere schwere Mängel zählten nicht) → nach vollem
  Wert, zwei schwere = Sicherheit niedrig, Deckel 25 %; B3 (rechnerische Kapitalbindung in den Plankosten verzerrte die Kalibrierung) →
  getrennt gespeichert und herausgerechnet; B4 (Webasto-Dachluke als Heizung) → Muster enger; B5 dokumentiert; B6 (Plan-Standzeit nach
  heutigem Monat) → aus Bewertung/Kalkulation; B7 (Tippfehler in der Saison ließ jede Bewertung abstürzen) → verständliche Meldung;
  B8 Versionsvergleich numerisch; B9 .bat-Artefakte nicht committet. Regressionstests ergänzt; Korrekturen nicht erneut von der QA geprüft.
- **Betreiberfragen (konservativ entschieden):** Staffel 2,0/2,5/3,5/4,5 %, Saison Sep +1, Okt/Nov +2, Dez/Jan +1, Zins 5 % auf 80 % des VK,
  Mängelrisiko höchstens 15 %.
- **Nächster sinnvoller Schritt:** Rückmeldung des Betreibers, danach P5-06 (Transportkosten ab konfigurierbarer Standort-PLZ).

## Statuspflege – P5-05 abgeschlossen, Stand für P5-06 (26.10.2026)

- **Erledigt:** PR #45 (P5-05) ist gemergt; alle CI-Prüfungen waren grün (Tests Linux und Windows, Start-Skripte, pip-audit). Der
  Arbeitsbaum des Pakets ist entfernt.
- **Nicht geprüft:** Handy-Ansicht, echter Datenbestand (wie im TEST-REPORT vermerkt).
- **Nächster Schritt:** P5-06 (Transportkosten ab konfigurierbarer Standort-PLZ). Start erst nach Freigabe durch den Betreiber.
- **Offene Betreiberfragen aus P5-05:** Gewährleistungsstaffel, Saisonzuschläge, Zinssatz 5 % auf 80 % des VK, Mängelrisiko höchstens 15 %.

## P5-04 – Angebots- gegen Abschlusspreise, Händler- gegen Privatpreise (25.10.2026) · Status: REVIEW

- **Auftrag:** „Arbeite p5-04 komplett aus“ (Betreiber, 25.10.2026, nach dem Merge von PR #43).
- **Verantwortlicher Agent:** Orchestrator (Umsetzung im Stil von `acquisition-analyst`); QA `qa-security-reviewer`; Doku Orchestrator.
- **Geänderte Dateien:** `wmscout/bewertung/rechner.py` (Händlerangebote, `haendlermarkt`, Obergrenze in `kette`), `bewertung/kalkulation.py`
  (E4, Auszug mit Händlern), `bewertung/kalibrierung.py` (`preissenkungen`, `marktbeobachtung`), `web/api.py`, `scout.py`,
  `vorlagen/kalibrierung.html`, `vorlagen/report.html`, `web/static/mobil.js`, `sw.js` (wm-scout-18), `config.yaml`; Tests
  `test_preisarten.py` (neu), `test_anbieter.py` (Auszug enthält Händlerangebote), `test_spannen.py` (Rechenstand ≥ E3); Doku ADR-055,
  `docs/RECHNER-ANALYSE.md`, ROADMAP (P5-03 DONE, P5-04 REVIEW), README.
- **Implementierte Funktionen:** siehe ADR-055. Keine Schemaänderung.
- **Tests:** siehe TEST-REPORT.
- **Review-Ergebnis:** QA **Ablehnung** wegen B1 (kritisch: drei Miet-, Raten- oder Lockangebote von Händlern drückten den Max-EK auf 0
  bzw. −57 %) → Händlerangebote unter 80 % des Privatniveaus zählen nicht, Händlerniveau unter dem Privatniveau = Datenkonflikt ohne
  Obergrenze, Händler-VK nie unter dem Marktwert privat; B2 (hoch: Spanne und Szenarien fielen bei aktiver Obergrenze zusammen,
  Sicherheit blieb „hoch“) → Obergrenze am unteren/oberen Viertel der Händlerangebote, Szenarien je Viertel, Sicherheit höchstens
  „mittel“; B3 (Marktbeobachtung je Inserat, wieder eingestellte Fahrzeuge als verschwunden) → je Fahrzeug, Verfügbarkeitsregel der App;
  B4 ADR angepasst; B5 Schalter streng; B6 (.bat-Artefakte, .venv-Link) beim Commit beachtet. Regressionstests ergänzt; Korrekturen
  nicht erneut von der QA geprüft.
- **Betreiberfragen (konservativ entschieden):** Obergrenze ab 3 Händlerangeboten, 5 % Verhandlung beim Händler; Marktbeobachtung nur als
  Hinweis.
- **Nächster sinnvoller Schritt:** Rückmeldung des Betreibers, danach P5-05 (Ausstattung und Mängel; Reparatur-, Gewährleistungs-, Standkostenrisiko).

## P5-03 – Spannen statt Punktwerte, Abschlag bei unbekannter Marke, Mängelliste (25.10.2026) · Status: REVIEW

- **Auftrag:** Betreiber 25.10.2026 nach dem Merge von PR #42 (Antwort auf die Fragen zu P5-02): unbekannte Marke schmälert den
  Verkaufspreis, nur Hinweis an den Ankäufer; Bepreisung als Spanne; Mängel als Liste beim Inserat. Rückfrage beantwortet: unbekannte
  Marke, 5 %.
- **Verantwortlicher Agent:** Orchestrator (Umsetzung im Stil von `acquisition-analyst` und `scout-ui-engineer`); QA `qa-security-reviewer`.
- **Geänderte Dateien:** `wmscout/bewertung/rechner.py` (`kette`, `marke_unbekannt`, Spannen, Mängel), `bewertung/auswertung.py`
  (unbekannte Art), `bewertung/anschreiben.py` (Hinweis), `bewertung/kalkulation.py` (E3), `bewertung/ergebnis.py` und
  `bewertung/kalibrierung.py` (Abschlag im Plan), `normalisierung/fahrzeug.py` (Werks-Camper), `web/api.py`, `vorlagen/report.html`, `vorlagen/anfragen.html`,
  `web/static/mobil.js`, `sw.js` (wm-scout-17), `config.yaml`; Tests `test_spannen.py` (neu), `test_anschreiben.py` (Hinweislisten der
  Testfahrzeuge ohne Marke), `test_vergleichsauswahl.py`, `test_statusseite.py` (Service-Worker-Version als Mindestwert), `test_seitenimport.py`,
  `test_kleinanzeigen_echt.py`, `test_mobilede.py` (Art-Hinweise ohne den neuen Markenhinweis geprüft); Doku ADR-054,
  `docs/RECHNER-ANALYSE.md`, ROADMAP (P5-02 DONE, P5-03 REVIEW), README.
- **Implementierte Funktionen:** siehe ADR-054. Keine Schemaänderung.
- **Tests:** siehe TEST-REPORT.
- **Review-Ergebnis:** QA „Freigabe mit Auflagen“ (nein bis B1/B2), kein kritischer Befund. B1 (hoch: VW California, Marco Polo,
  Nugget als „Marke unbekannt“ → −5 % und falscher Hinweis) → Werks-Camper haben eine Marke; B2 (Spanne umschloss den Punktwert bei
  dichten Daten nicht, Breite 0) → nach außen gerundet, mindestens 500 €; B3 (Kalibrierung hätte den Markenabschlag dem Händleraufschlag
  zugeschlagen) → Abschlag im Plan gespeichert, Fälle getrennt, eigener Vorschlag; B4 (Abschlag in Kalkulation und Verkaufsanfrage
  unsichtbar) → Annahmen-Zeile, Anfrage-Ansicht mit Spanne, Hinweis, Mängeln; B5 (Max-EK 0 uneinheitlich) → Spanne nur bei oberer
  Grenze > 0; B6 (alte E2-Kalkulationen gelten als andere Version) dokumentiert. Regressionstests ergänzt; Korrekturen nicht erneut von
  der QA geprüft.
- **Betreiberfragen (konservativ entschieden):** Spannen auf 500 € gerundet; Verkäufer- und Händlerportal unverändert.
- **Nächster sinnvoller Schritt:** Rückmeldung des Betreibers, danach P5-04 (Angebots- vs. Transaktionspreise, Händler- vs. Privatpreise).

## P5-02 – Vergleichsauswahl nach Marke, Modellreihe und Fahrzeugklasse (25.10.2026) · Status: REVIEW

- **Auftrag:** „Stelle 5-02 fertig“ (Betreiber, 25.10.2026, nach dem Merge von PR #41).
- **Verantwortlicher Agent:** Orchestrator (Umsetzung im Stil von `acquisition-analyst`); QA `qa-security-reviewer`; Doku Orchestrator.
- **Geänderte Dateien:** `wmscout/normalisierung/fahrzeug.py` (Länge, Basisfahrzeug), `wmscout/bewertung/rechner.py` (Ähnlichkeitsstufen,
  Fahrzeugklasse, Erklärung), `wmscout/bewertung/kalkulation.py` (Rechenstand E2, Feld `modell`, Gewichte eingefroren), `config.yaml`
  (`rechner.vergleich_aehnlichkeit`), Tests `test_vergleichsauswahl.py` (neu), `test_deal.py` (Versionsprüfung unabhängig von „E1“);
  Doku ADR-053, `docs/RECHNER-ANALYSE.md`, ROADMAP (P5-01 DONE, P5-02 REVIEW), README.
- **Implementierte Funktionen:** siehe ADR-053. Keine Schemaänderung; kein Angebot wird ausgeschlossen, nur gewichtet.
- **Tests:** siehe TEST-REPORT.
- **Review-Ergebnis:** QA **Ablehnung** wegen B1 (hoch: ein einzelnes gleiches Modell mit Wunschpreis überstimmte 7 andere Angebote,
  Max-EK +15–20 %, Sicherheit stieg auf „hoch“) → flachere Gewichte, Deckel 25 % je Angebot, Streuung mindestens ungewichtet;
  B2 (Basismarke Fiat/Ducato als „gleiches Modell“, Modell ohne Grundriss) → keine Markenstufe bei Basismarke, „Modell“ nur mit Grundriss;
  B3 (Längen von Markise/Kabel/Stellplatz/Anhänger) → Zubehörfilter, Bindestrich; B4 (Basisfahrzeug nach Listenreihenfolge) → erste
  Nennung; B5 (Knaus/Dethleffs ohne Klasse) → Klasse „Mittel“; B6 Hinweis an den Mustern; B7 Einzahl. Alle mit Regressionstests.
  Korrekturen nicht erneut von der QA geprüft.
- **Betreiberfragen (konservativ entschieden):** Gewichte 2,5/1,8/1,0/0,7/0,5, Einzelangebot höchstens 25 %, Länge −40 % je Meter (bis 40 %),
  anderes Basisfahrzeug ×0,8; bekannte Marken ohne Klasseneintrag gelten untereinander als „Mittel“.
- **Bekannte Risiken:** Länge/Basisfahrzeug nur, wenn der Text sie nennt; gespeicherte Kalkulationen mit Rechenstand E1 gelten beim
  Nachrechnen als „andere Version“.
- **Nächster sinnvoller Schritt:** Rückmeldung des Betreibers, danach P5-03 (Marktwertspannen und Unsicherheit).

## P5-01 – Rechner analysieren, Kalibrierung mit tatsächlichen Ankaufspreisen (25.10.2026) · Status: REVIEW

- **Freigabe:** Phase 5 vom Betreiber freigegeben (25.10.2026, „Phase 5 beginnen Schritt für Schritt“) – damit Phase 4 abgenommen;
  „Schritt für Schritt“: nach P5-01 Bericht und Rückmeldung abwarten.
- **Verantwortlicher Agent:** Orchestrator (Umsetzung im Stil von `acquisition-analyst`, Migration wie `scout-data-engineer`); QA
  `qa-security-reviewer`; Doku Orchestrator.
- **Geänderte Dateien:** `docs/RECHNER-ANALYSE.md` (neu: Formelkette, gerechnete Empfindlichkeit, Schwächen S1–S8 mit Paketen),
  `wmscout/bewertung/kalibrierung.py` (neu), `wmscout/migrationen.py` (v20 `kalibrierung_faelle`), `wmscout/web/api.py`
  (`/kalibrierung`, `/api/kalibrierung`, Nachtragen/Löschen), `wmscout/audit.py`, `vorlagen/kalibrierung.html` (neu),
  `vorlagen/ankaeufe.html` (Link für den Inhaber), `wmscout/ankauf.py` (Plan speichert den Parameterstand), `scout.py` (`kalibrierung`),
  Tests `test_kalibrierung.py` (neu); Doku ADR-052,
  ROADMAP (Phase 4 DONE, Phase 5 freigegeben, P4-05 DONE, P5-01 REVIEW), ARCHITECTURE, README.
- **Implementierte Funktionen:** siehe ADR-052. Keine Wirkung auf die Bewertung; Vorschläge ändern nichts automatisch.
- **Tests:** siehe TEST-REPORT.
- **Review-Ergebnis:** QA „Freigabe mit Auflagen“, kein kritischer Befund. B1 (hoch: Altfälle mit heutigen Vergleichsangeboten zum
  früheren Kaufdatum nachgerechnet → Plan systematisch zu niedrig, Vorschläge verzerrt) → nur Marktmodell; B2 (eingefrorener Plan:
  übernommene Korrektur würde erneut vorgeschlagen) → Parameterstand im Plan gespeichert, Vorschläge je Fall relativ dazu; B3 (unterer
  Median bei gerader Anzahl) → Interpolation; B4 (verkauft ohne erfasste Kosten zählte als 0) → unbekannt; B5 (unplausible Vorschläge,
  falsche Genauigkeit) → Warnung außerhalb des üblichen Bereichs, Rundung 0,01; B6 (Banker's Rounding) → kaufmännisch; B7
  (Bezugsdaten) dokumentiert; B8 (Max-EK 0 fiel still heraus) → gesondert gezählt. Eigene Funde im Browser: B4 ebenso, Prozenttext
  „-6%“ → „−6 %“. Korrekturen nicht erneut von der QA geprüft.
- **Betreiberfragen (konservativ entschieden):** Vorschläge ab 5 Fällen, Toleranzen VK 5 %, Kosten 300 €, Standzeit 30 Tage; den Bericht
  sieht im Team nur der Inhaber; Kostenabweichung wird als Vorschlag der Aufbereitung zugeschlagen (Alternative genannt).
- **Bekannte Risiken:** Nachgerechnete Altfälle nutzen die heutige Vergleichsbasis; wenige Fälle sagen wenig (Belastbarkeit wird
  ausgewiesen).
- **Nächster sinnvoller Schritt:** Rückmeldung des Betreibers zu P5-01, danach P5-02 (Vergleichsauswahl nach Marke/Modellreihe/Fahrzeugklasse).

## P4-05 – Abdeckung und Suchlücken messen (25.10.2026) · Status: REVIEW

- **Verantwortlicher Agent:** Orchestrator (Umsetzung im Stil von `scout-data-engineer`); QA `qa-security-reviewer`; Doku Orchestrator.
- **Geänderte Dateien:** `wmscout/abdeckung.py` (neu), `wmscout/bewertung/auswertung.py` (`bewerte_alle(…, erstmals_seit=…)`),
  `wmscout/datenbank.py` (`erstmals_seit`), `wmscout/normalisierung/geo.py` (`plz_bereiche`), `wmscout/web/api.py` (`/abdeckung`,
  `/api/abdeckung`, Zwischenspeicher), `vorlagen/abdeckung.html` (neu), `vorlagen/status.html` (Link), `scout.py` (`abdeckung`), Tests
  `test_abdeckung.py` (neu); Doku ADR-051, ROADMAP (P4-04 DONE, P4-05 REVIEW, Kennzahl Importerfolg), README.
- **Implementierte Funktionen:** siehe ADR-051. Keine Schemaänderung, nur lesen.
- **Tests:** siehe TEST-REPORT.
- **Review-Ergebnis:** QA „Freigabe mit Auflagen“, kein kritischer Befund. B1 (hoch: Bearbeitungsstatus senkte „relevante
  Privatangebote“) → Filter ohne Status; B2 (wieder eingestellte Altfahrzeuge als neu, nicht transitive Gruppen) → Zusammenhangskomponenten,
  nur Fahrzeuge mit allen Inseraten im Zeitraum; B3 (39 s unter der App-Sperre bei 6.000 Inseraten/365 Tagen) → Zwischenspeicher 5 min,
  App höchstens 90 Tage; B4 (Detailabruf/„gelöscht“ zählten als Eingang) → nur neu/geändert; B5 (Zeitraum nicht kalendertagsgenau) → ab
  Mitternacht; B6 Kennzahl in der ROADMAP angepasst; B7 Kommentar. Korrekturen nicht erneut von der QA geprüft.
- **Betreiberfragen (konservativ entschieden):** Standardzeitraum 30 Tage; „unklar“-Hinweis ab 50 % (mind. 4 Treffer); Lücken ab 2 Tagen;
  keine gespeicherte Zeitreihe der Kennzahlen.
- **Bekannte Risiken:** Laufzeit bei großen Beständen (siehe ADR-051); ohne Pull-Quelle spiegeln Gebietslücken vor allem die eigenen Suchaufträge.
- **Nächster sinnvoller Schritt:** Abnahme von Phase 4 durch den Betreiber (P4-06 bleibt BLOCKED bis API-Zugang), danach Freigabe Phase 5.

## P4-04 – Laufprotokoll, Intervalle je Quelle, Pause nach Sperre, Statusseite (24.10.2026) · Status: REVIEW

- **Verantwortlicher Agent:** Orchestrator (Umsetzung im Stil von `source-integrations`, Migration wie `scout-data-engineer`); QA
  `qa-security-reviewer`; Doku Orchestrator.
- **Geänderte Dateien:** `wmscout/migrationen.py` (v19), `wmscout/laufprotokoll.py` (neu), `wmscout/importer.py`, `wmscout/app.py`,
  `scout.py` (`lauf --sofort`, `quellen liste`), `wmscout/web/api.py` (`/status`, `/api/status`), `vorlagen/status.html` (neu),
  `vorlagen/report.html`, `wmscout/web/static/mobil.js`, `sw.js` (wm-scout-16), `config.yaml`, Tests `test_statusseite.py` (neu),
  `test_app_threads.py` (Ersatz-Suchlauf nimmt den Auslöser), `test_reimport.py` (Laufprotokoll nicht im Bestandsvergleich),
  `test_neuigkeiten.py` (Versionsprüfung ≥ 15); Doku ADR-050, ROADMAP (P4-03 DONE, P4-04 REVIEW), ARCHITECTURE, README.
- **Implementierte Funktionen:** siehe ADR-050.
- **Tests:** siehe TEST-REPORT.
- **Review-Ergebnis:** QA „Freigabe mit Auflagen“. B1 (hoch: Pause/Intervall werteten nur die letzten 200 Zeilen aus – nach vielen
  übersprungenen Läufen endete die Pause zu früh) → Auswertung über das Zeitfenster ohne Anzahlgrenze, Test mit 250 Läufen; B2 (geändertes
  Layout zählte nicht als Fehler der Quelle) → Fehler je Quelle; B3 (beschädigte JSON-Zeile ließ Läufe scheitern) → überspringen und
  melden; B5 (letzter Import nur aus 200 Zeilen) → eigene Abfrage je Eingang; B4, B7 dokumentiert; B6 (Symlink/.bat nicht stagen)
  beachtet. Eigene Funde im Browser: Datum der Warnung im ISO-Format, rechtsbündige Spalte. Korrekturen nicht erneut von der QA geprüft.
- **Betreiberfragen (konservativ entschieden):** Pause nach Sperre 24 h; keine Intervalle je Quelle voreingestellt; Läufe von Hand warten
  nicht; die Statusseite sehen alle Team-Mitglieder (ohne Personendaten), nicht der Händler-Zugang.
- **Bekannte Risiken:** Ohne freigegebene Pull-Quelle zeigt die Seite vor allem Importe; die Intervalle wirken erst mit einer Freigabe.
- **Nächster sinnvoller Schritt:** P4-05 Suchlücken und Abdeckung messen.

## P4-03 – Neuigkeiten: frisch eingegangen und Preissenkungen hervorheben, priorisieren, melden (24.10.2026) · Status: REVIEW

- **Verantwortlicher Agent:** Orchestrator (Umsetzung im Stil von `source-integrations`/`scout-ui-engineer`); QA `qa-security-reviewer`;
  Doku Orchestrator.
- **Geänderte Dateien:** `wmscout/bewertung/neuigkeit.py` (neu), `bewertung/auswertung.py`, `datenbank.py` (Erhöhung setzt Senkung zurück),
  `web/api.py`, `app.py`, `benachrichtigung.py`, `scout.py`, `ausgabe.py`, `vorlagen/report.html`, `web/static/mobil.js`, `mobil.css`,
  `sw.js` (wm-scout-15), `config.yaml` (`neuigkeiten`, `email.preissenkungen_melden`), Tests `test_neuigkeiten.py` (neu); Doku ADR-049,
  ROADMAP (P4-02 DONE, P4-03 REVIEW), README.
- **Implementierte Funktionen:** siehe ADR-049. Keine Schemaänderung, keine Wirkung auf die Bewertung, kein Netzabruf.
- **Tests:** siehe TEST-REPORT.
- **Review-Ergebnis:** QA „Freigabe mit Auflagen“, kein kritischer Befund. B1 (gesperrte Inserate, z. B. gewerblich, als „jetzt im Rahmen“
  ganz oben und in der Mail) → keine Neuigkeit bei Sperre; B2 (Dubletten doppelt gemeldet) → je Fahrzeug einmal in Hinweis und Mail;
  B3 (kleine Senkung über die Max-EK-Grenze ging verloren) → „im Rahmen“ ohne Deutlichkeitsschwelle; B4 (nach Erhöhung weiter „gesenkt“,
  auch im Nachfassen) → Import setzt die gemerkte Senkung zurück; B5 („Max-EK 0 €“, „None“ in der Mail) → „–“, „Ort ?“; B6 Einzahl/Mehrzahl,
  Doku zum Mailverhalten; B7 CSV-Spalte dokumentiert; B8 nur Hinweis (Zeitumstellung). Eigener Fund im Browser: Tooltip mit Dezimalpunkt →
  Komma. Korrekturen nicht erneut von der QA geprüft.
- **Betreiberfragen (konservativ entschieden):** Schwellen 48 h / 14 Tage / 3 % oder 500 € in `config.yaml`; Preissenkungen per Mail
  standardmäßig an; keine WhatsApp-Meldung für Senkungen (Vorlage bei Meta nötig); Bewertung unverändert.
- **Bekannte Risiken:** Nur Eingänge mit Preis lassen eine Senkung erkennen; der Hinweis nach Mail-/Seiten-Importen fehlt (nur Kachel/Filter).
- **Nächster sinnvoller Schritt:** P4-04 Intervalle je Quelle, Suchläufe und Fehler überwachen (Statusseite).

## P4-02 – Suchgebiete: bundesweit, Umkreis, PLZ-Bereiche (24.10.2026) · Status: REVIEW

- **Verantwortlicher Agent:** Orchestrator (Umsetzung im Stil von `source-integrations`/`scout-ui-engineer`, Migration wie `scout-data-engineer`);
  QA `qa-security-reviewer`; Doku Orchestrator.
- **Geänderte Dateien:** `wmscout/migrationen.py` (v18), `wmscout/normalisierung/geo.py` (`plz_bereich_bekannt`), `wmscout/suchprofile.py`,
  `wmscout/web/api.py`, `wmscout/web/static/suchprofile.js`, `vorlagen/report.html` (CSS), Tests `test_suchgebiete.py` (neu),
  `test_suchprofile.py` (erwartete Felder); Doku ADR-048, ROADMAP (P4-01 DONE, P4-02 REVIEW), ARCHITECTURE, README.
- **Implementierte Funktionen:** siehe ADR-048. Suchgebiet je Suchprofil, Filter über eingegangene Daten, kein Abruf, keine Wirkung auf die
  Bewertung. Handy ohne Änderung (Filter wirkt über die Profilauswahl).
- **Tests:** siehe TEST-REPORT.
- **Review-Ergebnis:** QA „Freigabe mit Auflagen“, keine kritischen oder hohen Befunde. B1 (`gebiet=False` still „bundesweit“) → nur
  leer/fehlend; B2 (sehr lange Fehlermeldung, leerer Eintrag) → Meldung gekürzt, „leerer Eintrag“; B3 (verstecktes Radiusfeld geprüft) →
  nur beim Umkreis; B4 („None km um None“ bei unvollständiger Zeile) → Ersatztext; B5 (genäherte PLZ knapp außerhalb hart „nein“) → bis
  20 km „unklar“; B6 Doku. Eigener Fund im Browser: ein ungültiger Wert im versteckten Radiusfeld blockierte über die Formularprüfung des
  Browsers das Speichern → versteckte Felder werden deaktiviert. Korrekturen nicht erneut von der QA geprüft.
- **Betreiberfragen (konservativ entschieden):** „bundesweit“ schließt Orte im Ausland nicht aus (wie bisher); Umkreis in km Fahrstrecke
  wie die angezeigte Entfernung; keine Bundesländer (fehlende amtliche Zuordnung).
- **Bekannte Risiken:** Entfernungen sind Schätzungen über PLZ-Mittelpunkte.
- **Nächster sinnvoller Schritt:** P4-03 neue Angebote priorisieren, Preissenkungen erkennen und melden.

## P4-01 – Suchprofile als Filter, Abdeckungscheckliste je Plattform (24.10.2026) · Status: REVIEW

- **Freigabe:** Betreiber am 24.10.2026: „Phase 4 starten mit P4-01“ (zugleich Abnahme von Phase 3, ROADMAP aktualisiert).
- **Verantwortlicher Agent:** Orchestrator (Umsetzung im Stil von `source-integrations`/`scout-ui-engineer`, Migration wie `scout-data-engineer`);
  QA `qa-security-reviewer`; Doku Orchestrator.
- **Geänderte Dateien:** `wmscout/migrationen.py` (v17), `wmscout/suchprofile.py` (neu), `wmscout/web/api.py`, `wmscout/audit.py`,
  `vorlagen/report.html`, `wmscout/web/static/suchprofile.js` (neu), `mobil.js`, `sw.js` (wm-scout-14), Tests `test_suchprofile.py` (neu),
  `test_datenqualitaet.py` (Versionsprüfung ≥ 13); Doku ADR-047, ROADMAP, ARCHITECTURE, README.
- **Implementierte Funktionen:** siehe ADR-047. Profile filtern nur, kein Netzabruf, keine Wirkung auf die Bewertung.
- **Tests:** siehe TEST-REPORT.
- **Review-Ergebnis:** QA „Freigabe mit Auflagen“, kein kritischer Befund. B1 (Desktop-Filter endete bei 200 Treffern) → eigener Endpunkt
  `/api/suchprofil/<id>/treffer` ohne Grenze, Test mit 260 Inseraten; B2 (`profil=²` → 500) → nur ASCII-Ziffern; B3 (Notiz der Checkliste
  beim Speichern gelöscht) → bleibt ohne Schlüssel erhalten; B4 (Modell als Teiltext) → ganze Wörter; B5 (Leerzeichen in Adressen) → abgelehnt;
  B6 („letzter Treffer“ zählte „unklar“) → nur „passt“; B7 (Zahlen im Formular) → `valueAsNumber`, ganze Zahlen; B8 Doku; B9 (AutoScout24
  per API als angelegt) → abgelehnt. Eigener Fund im Browser: geöffnetes Profil klappte nach dem Speichern zu → bleibt offen.
  Korrekturen nicht erneut von der QA geprüft.
- **Betreiberfragen (konservativ entschieden):** Pflege nur durch den Inhaber (Mitarbeiter lesen und filtern); „unklar“ wird standardmäßig
  angezeigt; Profile wirken nur als Filter, nicht auf Ampel, Max-EK oder Sperre; `config.yaml → suchen` bleibt für den Suchlauf unverändert.
- **Bekannte Risiken:** Zuordnung nutzt die erkannte Fahrzeugart und Marke – Fehler der Erkennung wirken auf den Filter („Sonstige“ → unklar).
- **Nächster sinnvoller Schritt:** P4-02 Suchgebiete und PLZ-Regionen (bauen auf den Profilen auf).

## P3-08 – Datenqualität: Markierungen und Wert je Fahrzeug (23.10.2026) · Status: REVIEW

- **Verantwortlicher Agent:** Orchestrator (Umsetzung im Stil von `scout-data-engineer`, kleine Oberflächenteile); QA `qa-security-reviewer`;
  Doku Orchestrator. Schließt P2-10 (Datenqualität je Quelle) mit ab.
- **Geänderte Dateien:** `wmscout/normalisierung/qualitaet.py` (neu), `wmscout/bewertung/auswertung.py`, `wmscout/web/api.py`
  (`datenqualitaet`, `GET /api/datenqualitaet`), `wmscout/ausgabe.py` (CSV), `scout.py` (`qualitaet`), `vorlagen/report.html`, `mobil.js`,
  `mobil.css`, `sw.js` (wm-scout-13), Tests `test_datenqualitaet.py` (neu), `test_kontakte.py` (Versionsprüfung); Doku ADR-046, ROADMAP
  (P3-07 DONE, P3-08 REVIEW, P2-10 DONE), ARCHITECTURE, README.
- **Implementierte Funktionen:** siehe ADR-046. Keine Schemaänderung.
- **Tests:** siehe TEST-REPORT.
- **Review-Ergebnis:** QA „Freigabe mit Auflagen“, kein kritischer Befund. B1 (km aus Beschreibung, z. B. „5.000 km seit Inspektion“) → nur
  Titel; B2 (Baujahr = Modelljahr) → erst ab > 1 Jahr; B3 (beliebiges Wort zwischen „EZ“ und Jahr) → enges Muster, TT.MM.JJJJ ergänzt;
  B4 (quadratischer Aufwand bei Gruppen) → je Inserat einmal; B5 (ohne Datum als älter gewertet) → nicht verglichen; B6 Preisgrenze 750.000 €;
  B7 Zahlen als Text. Korrekturen nicht erneut von der QA geprüft.
- **Betreiberfragen (konservativ entschieden):** keine Wirkung auf Ampel, Max-EK oder Sperre (nur Anzeige); Schwellen im Code, nicht in
  `config.yaml`.
- **Bekannte Risiken:** Regeln an nachgebauten Texten geprüft; echte Anzeigentexte können weitere Falschmarkierungen zeigen.
- **Nächster sinnvoller Schritt:** Abschluss Phase 3 (Abnahme durch den Betreiber), danach Freigabe Phase 4.

## P3-07 – Indizes nach Abfrageplan, Vorfilter der Vergleichsauswahl (23.10.2026) · Status: REVIEW

- **Verantwortlicher Agent:** Orchestrator (Messung und Umsetzung im Stil von `scout-data-engineer`); QA `qa-security-reviewer`; Doku Orchestrator.
- **Vorgehen:** Profil der Bewertung auf nachgebautem Bestand (90 % in `Rechner.vergleiche`); alle in 13 Testmodulen ausgeführten
  SQL-Anweisungen mitgeschnitten (370 verschiedene) und mit `EXPLAIN QUERY PLAN` auf 3.000 Inseraten auf Tabellendurchläufe geprüft.
- **Geänderte Dateien:** `wmscout/bewertung/rechner.py` (`Vergleichsliste`), `wmscout/bewertung/auswertung.py`, `wmscout/migrationen.py`
  (Schritt 16), Tests `test_vorfilter.py` (neu); Doku ADR-045, ROADMAP (P3-06 DONE, P3-07 REVIEW), ARCHITECTURE (R12).
- **Implementierte Funktionen:** siehe ADR-045.
- **Tests:** siehe TEST-REPORT.
- **Review-Ergebnis:** QA „Freigabe mit Auflagen“, nur NIEDRIG. B1 (nicht ganzzahliges Jahr fiel still heraus) → Restliste; B2 (Änderung bei
  gleicher Länge) → jede Listenänderung verwirft den Index; B3 (Kalkulations-Auszug ohne Vorfilter) → Backlog; B4 kein Handlungsbedarf.
  Korrekturen nicht erneut von der QA geprüft.
- **Bekannte Risiken:** Messung auf nachgebauten Daten; gespeicherte Bewertungen und die fachliche Abgrenzung der Vergleichsbasis offen (P5).
- **Nächster sinnvoller Schritt:** P3-08 (Markierungen für unvollständige/widersprüchliche Angaben, Datenqualitätswert).

## P3-06 – Kontakte als Ereignisse (23.10.2026) · Status: REVIEW

- **Verantwortlicher Agent:** Orchestrator (Umsetzung im Stil von `scout-data-engineer`, inkl. kleiner Oberflächenteile); QA
  `qa-security-reviewer`; Doku Orchestrator.
- **Geänderte Dateien:** `wmscout/kontakte.py` (neu), `wmscout/migrationen.py` (Schritt 15), `wmscout/datenbank.py` (Ereignisse in
  `setze_status`/`nachgefasst`, `bestaetige_kontakt`, `kontakte_zu`), `wmscout/web/api.py` (`kanal`, `kontakte`, `GET /api/kontakte/<id>`,
  `POST /api/kontakt/<id>/bestaetigen`), `wmscout/audit.py`, `wmscout/datenrechte.py` (Anonymisierung), `vorlagen/report.html`, `mobil.js`,
  `mobil.css`, `sw.js` (wm-scout-12), Tests `test_kontakte.py` (neu), `test_anbieter.py` (Schritt-14-Tests bis 14); Doku ADR-044 (+ Verweis
  in ADR-012), ROADMAP (P3-05 DONE, P3-06 REVIEW, F7), ARCHITECTURE.
- **Implementierte Funktionen:** siehe ADR-044.
- **Tests:** siehe TEST-REPORT.
- **Review-Ergebnis:** QA „Freigabe mit Auflagen“, kein kritischer Befund. B1 HOCH (bestätigtes Nachfassen an einem noch nicht kontaktierten
  Inserat setzte weder Status noch Team-Kontakt) → läuft als erster Kontakt über den Status; B2 (älteres offenes Anschreiben blieb ewig
  offen) und B3 (Rückgängig ließ den alten Text bestätigbar) → `verworfen_am`; B4 (neuer Brief überschrieb ein offenes Nachfassen) →
  eigenes Anschreiben; B5 (Altbestand nach App-Bestätigung) → Herkunft „app“; B6 Desktop-Hinweis nach dem Nachfassen; B7 `.bat`-Zeilenenden
  nicht gestaged; B8 Versionsprüfung wieder exakt. Korrekturen nicht erneut von der QA geprüft.
- **Betreiberfragen (konservativ entschieden):** F7 – alte Kontakte bleiben im Status, im Verlauf als „Altbestand“ (Kanal unbekannt);
  Nachfassen gilt erst nach „gesendet ✓“ als gesendet (die Erinnerung über `nachgefasst_am` bleibt wie bisher); Kanalwahl nur per API.
- **Bekannte Risiken:** Ein irrtümlich bestätigter Kontakt lässt sich nicht stornieren; nachgebaute Daten.
- **Nächster sinnvoller Schritt:** P3-07 (Indizes, Vorfilter der Vergleichsauswahl).

## P3-05 – Privat/Händler mit Herkunft der Einstufung (23.10.2026) · Status: REVIEW

- **Verantwortlicher Agent:** Orchestrator (Umsetzung im Stil von `scout-data-engineer`, inkl. kleiner Oberflächenteile und P2-05d aus dem
  Bereich `acquisition-analyst`); QA `qa-security-reviewer`; Doku Orchestrator.
- **Geänderte Dateien:** `wmscout/anbieter.py` (neu), `wmscout/migrationen.py` (Schritt 14), `wmscout/datenbank.py` (Übernahmeregel,
  `setze_anbieter`, `gewerblich_zu` entfällt), `wmscout/importer.py` (Sonderregel Detailseite entfällt, steckt in der Regel),
  `wmscout/quellen/basis.py` (`Inserat.anbieter_herkunft`), Parser Kleinanzeigen/mobile.de, Kleinanzeigen-Adapter (Privatfilter),
  `wmscout/eingang/text.py`, `wmscout/bewertung/rechner.py` + `kalkulation.py` (P2-05d), `auswertung.py`, `ausgabe.py` (CSV),
  `wmscout/web/api.py` (`anbieter`, `POST /api/anzeige/<id>/anbieter`), `vorlagen/report.html`, `mobil.js`, `mobil.css`, `sw.js`
  (wm-scout-11), Tests `test_anbieter.py` (neu), `test_reimport.py`, `test_fahrzeuge.py`; Doku ADR-043, ROADMAP, ARCHITECTURE (R13),
  QUELLEN, README.
- **Implementierte Funktionen:** siehe ADR-043.
- **Tests:** siehe TEST-REPORT.
- **Review-Ergebnis:** QA „Freigabe mit Auflagen“, kein kritischer Befund. B1 HOCH (Auswahl „privat“ beim Text-Import hielt ein späteres
  PRO-Kennzeichen auf) → Händlerbeleg schlägt jedes „privat“ außer der App-Korrektur; B2 (Korrektur „unbekannt“ hielt nur bis zum nächsten
  Suchlauf) → eigene Herkunft `korrektur`; B3 (Testbericht fehlte) → nachgetragen; B4 („privat“ im Namen galt als Beleg) → nur feste
  Wendungen; B5 (Rechte) → Betreiberfrage; B6 (`.venv`-Verweis) → nicht gestaged. Fehlende Tests (Team-Betrieb: Token, Mitarbeiter, Händler,
  Audit) ergänzt. Korrekturen nicht erneut von der QA geprüft.
- **Betreiberfragen (konservativ entschieden):** F6 – Altbestand bleibt privat/gewerblich mit Herkunft „Altbestand“, kein Hinweis;
  Korrektur dürfen alle Team-Mitglieder (protokolliert) und sie bleibt gegen spätere Importe stehen; „privat“ im Text-Import hebt
  „gewerblich“ weiter nicht auf, nur die Korrektur.
- **Bekannte Risiken:** nachgebaute Seiten; schwache Einstufungen ohne Hinweis; gespeicherte Suchseiten zeigen ihren Privatfilter nicht.
- **Nächster sinnvoller Schritt:** P3-06 (`kontakte` als Ereignisse).

## P3-04 – Verfügbarkeit und zuletzt_bestaetigt (23.10.2026) · Status: REVIEW

- **Verantwortlicher Agent:** `scout-data-engineer` (inkl. kleiner Oberflächenteile); QA `qa-security-reviewer` mit Browser-Check;
  Doku Orchestrator.
- **Geänderte Dateien:** `wmscout/migrationen.py` (Schritt 13), `wmscout/verfuegbarkeit.py` (neu), `wmscout/datenbank.py`,
  `wmscout/ereignis_speicher.py`, `wmscout/importer.py`, `wmscout/bewertung/anschreiben.py`, `wmscout/bewertung/auswertung.py`,
  `wmscout/ausgabe.py` (CSV, KPI), `wmscout/web/api.py`, `config.yaml` (`verfuegbarkeit`), `vorlagen/report.html`, `mobil.js`,
  `mobil.css`, `sw.js` (wm-scout-10), Tests `test_verfuegbarkeit.py` (neu) und Anpassungen; Doku ADR-042, ROADMAP.
- **Implementierte Funktionen:** siehe ADR-042.
- **Tests:** siehe TEST-REPORT.
- **Review-Ergebnis:** QA „Freigabe mit Auflagen“. F1 HOCH (typische Privat-Titel wie „Rentner verkauft …“ wurden als verkauft
  gesperrt und ausgeblendet) → Positivliste; F2 (Team-Reservierung bei offline ausgeblendet) → laufende Arbeit bleibt sichtbar,
  Regel nur im Server; F3, F4 (ältere gespeicherte Seite/alte Mail hob offline auf) behoben; Abbruchtest Schritt 13 übernommen.
  Korrekturen nicht erneut von der QA geprüft.
- **Betreiberfragen (konservativ entschieden):** „reserviert“ sperrt nicht (nur Hinweis); Schwelle „vermutlich offline“ 14 Tage, nur
  Hinweis; „nur verfügbare“ standardmäßig an.
- **Bekannte Risiken:** Portal-eigene Reserviert-/Verkauft-Kennzeichen werden nicht gelesen; nachgebaute Testdaten.
- **Nächster sinnvoller Schritt:** P3-05 (Privat/Händler mit Herkunft).

## P3-03 – Vollständiger Preisverlauf und Re-Import-Test (21.10.2026) · Status: REVIEW

- **Verantwortlicher Agent:** `scout-data-engineer`; QA `qa-security-reviewer`; Doku Orchestrator.
- **Geänderte Dateien:** `wmscout/datenbank.py` (Mail-Zeitpunkt, Detailpreis mit Historie in einer Transaktion, `_ohne_personendaten`),
  `wmscout/importer.py` (Mail-Altersregel gegen Preisverlauf, Untergrenze Mail-Datum), `wmscout/preisverlauf.py` (neu),
  `wmscout/web/api.py` (`GET /api/preisverlauf`), Tests `test_reimport.py`, `test_preisverlauf.py` (neu), Doku ADR-041, ROADMAP.
- **Implementierte Funktionen:** siehe ADR-041. Keine Schemaänderung; P3-02c (Index) bleibt offen, weil keine Migration nötig war.
- **Tests:** siehe TEST-REPORT.
- **Review-Ergebnis:** QA „Freigabe mit Auflagen“, kein kritischer Befund. M1 (Detailpreis ohne Transaktion), M2 (Mail zwischen
  Suche und Detailabruf setzte Preis zurück), N1–N3 behoben. Vorab vom Orchestrator entschieden: Personendaten kommen nach
  Anonymisierung beim erneuten Einlesen nicht zurück (Lücke gefunden und geschlossen). Korrekturen nicht erneut von der QA geprüft.
- **Bekannte Risiken:** nachgebaute Seiten, Mails und Texte; Reihenfolgeschutz für Ereignisse offen.
- **Nächster sinnvoller Schritt:** P3-04 (Verfügbarkeit) oder Abschluss-Prüfung der Phase-3-Abnahme.

## P3-02b – Dubletten bestätigen, ablehnen, aufheben mit Wirkung (20.10.2026) · Status: REVIEW

- **Verantwortlicher Agent:** Backend `scout-data-engineer`, Oberfläche `scout-ui-engineer`, QA `qa-security-reviewer`; Doku Orchestrator.
- **Geänderte Dateien:** `wmscout/dubletten.py` (Entscheiden, Wirkung, Rechte), `wmscout/domaene.py` (`fahrzeug_status`),
  `wmscout/bewertung/auswertung.py` (Wirkung in `dubletten_ids`, `bewerte_alle`, `bewerte_zeilen`, Vergleichsbasis),
  `wmscout/datenbank.py` (Gruppe in der Team-Sperre, `anzeigen_zu`), `wmscout/web/api.py` (`POST /api/dubletten/bestaetigen|ablehnen|aufheben`,
  `GET /api/dubletten/entscheidungen`), `wmscout/audit.py`, `wmscout/verkauf.py`, `scout.py` (CLI, nur Einzelplatz),
  `wmscout/web/static/dubletten.js/.css` (neu), `vorlagen/report.html`, `vorlagen/mobil.html`, `mobil.js`, `sw.js` (wm-scout-9),
  Tests `test_dubletten_entscheiden.py`, `test_dubletten_oberflaeche.py` (neu), README, HANDY-APP, ADR-040 (Nachtrag), ROADMAP.
- **Implementierte Funktionen:** siehe ADR-040 Nachtrag P3-02b. Rechte: bestätigen Inhaber/Mitarbeiter, ablehnen/aufheben Inhaber,
  Händler nie. Keine Schemaänderung.
- **Tests:** siehe TEST-REPORT.
- **Review-Ergebnis:** QA „Freigabe mit Auflagen“, kein kritischer Befund. H1 (Gruppenmitglied ohne Preis sperrte Anschreiben nicht)
  und M1 (heuristische Nachbarn der Gruppenmitglieder fehlten in der Gruppenwirkung) behoben, N2 behoben; N1/N3 als P3-02c im Backlog.
  Korrekturen nicht erneut von der QA geprüft (Gegenproben durch den Agenten).
- **Bekannte Risiken:** Trefferqualität nur an synthetischen Daten; Service-Worker-Update im Browser und echte Geräte nicht geprüft.
- **Nächster sinnvoller Schritt:** P3-03 (Preisverlauf, Re-Import-Test).

## P3-02a – Fahrzeugidentität: Grundlage, Vorschläge nur lesend (20.10.2026) · Status: REVIEW

- **Verantwortlicher Agent:** Plan `scout-architect`; Umsetzung `scout-data-engineer`; QA `qa-security-reviewer`; Doku Orchestrator.
  Betreiberentscheidungen 20.10.2026: Rechte (bestätigen alle, ablehnen/aufheben Inhaber), Ablehnung hebt Sperre auf, nie automatisch,
  keine FIN/Personenmerkmale (ADR-040).
- **Geänderte Dateien:** `wmscout/migrationen.py` (Schritt 12), `wmscout/normalisierung/identitaet.py` (neu), `wmscout/dubletten.py`
  (neu), `wmscout/normalisierung/geo.py` (vorberechnete PLZ-Näherung, ab 2 Stellen ergebnisgleich), `wmscout/web/api.py`
  (`GET /api/dubletten-vorschlaege`), `scout.py` (`dubletten`), Tests `test_identitaet.py`, `test_dubletten_vorschlaege.py` (neu),
  `test_fahrzeuge.py`; Doku ADR-040, Nachtrag ADR-039, ROADMAP (P3-02 geteilt in a/b).
- **Implementierte Funktionen:** Schema v12 (Entscheidungen mit Lösch- und Änderungsschutz, Zuordnungen nur anfügbar); Vergleich zweier
  Inserate mit Stufe „hoch“/„mittel“ und Gründen; Blockbildung mit Obergrenze; Vorschlagsliste lesend für Inhaber und Mitarbeiter.
  Bewertung, Anschreiben und Team-Sperre unverändert.
- **Tests:** siehe TEST-REPORT.
- **Review-Ergebnis:** QA „Freigabe mit Auflagen“, kein kritischer Befund. B1 (verschiedene Grundrisse als „hoch“), B2 (quadratische
  Laufzeit ohne Grenze unter der App-Sperre), B3 (gleichzeitig aktive Händlerinserate), B4 (tautologischer Wirkungstest), B6, B7 behoben,
  B5 (Schutz der Entscheidungen) im Schema ergänzt; `PRAGMA foreign_keys` und Rechnen außerhalb der App-Sperre offen für P3-02b.
  Korrekturen nicht erneut von der QA geprüft (Gegenproben durch den Agenten).
- **Bekannte Risiken:** Trefferqualität nur an synthetischen Daten; Modellnummer-Erkennung heuristisch; flakiger Zeittest in
  `test_text_import_korrektur.py` (QA B8, Backlog).
- **Nächster sinnvoller Schritt:** P3-02b.

## P3-01 – Fahrzeuge getrennt von Inseraten, Schema v11 (20.10.2026) · Status: REVIEW

- **Phase:** 3 (Datenbank und Marktbeobachtung), freigegeben vom Betreiber am 18.10.2026; Phase 2 abgeschlossen (PR #23–#25).
  Betreiberentscheidungen: Ankaufsstatus bleibt am Inserat; Rückweg = Sicherung `vor-v11` (ADR-039).
- **Verantwortlicher Agent:** Plan `scout-architect`; Umsetzung `scout-data-engineer`; QA `qa-security-reviewer`; Doku Orchestrator.
- **Geänderte Dateien:** `wmscout/migrationen.py` (Schritt 11, Invarianten), `wmscout/datenbank.py` (lesend: `fahrzeug_id_zu`,
  `inserate_von_fahrzeug`), Tests `test_fahrzeuge.py` (19, neu), `test_migration.py`/`test_ereignisse.py` (Versionslisten über
  `AKTUELLE_VERSION`), Doku ADR-039 (ADR-011 teilweise ersetzt), ROADMAP, ARCHITECTURE.
- **Implementierte Funktionen:** Tabelle `fahrzeuge`, Spalte `inserate.fahrzeug_id` mit Index; jedes vorhandene Inserat bekommt genau ein
  Fahrzeug, neue Inserate per Trigger; nichts wird zusammengeführt; keine bestehenden Daten verändert. Sicherung vorher, eine
  Transaktion, idempotent, Invarianten (Zeilenzahlen, 1:1, keine Lücken) mit Rollback.
- **Tests:** siehe TEST-REPORT.
- **Review-Ergebnis:** QA FREIGABE, kein kritischer/hoher/mittlerer Befund. Abbruch an allen 27 Stellen des Schritts → vollständiger
  Rollback; alter Code lehnt v11-Datenbank ab, ohne zu schreiben; Trigger-ID-Rückgabe korrekt. 4 niedrige Hinweise: zwei Testmängel
  behoben, zwei als Hinweis in ADR-039 bzw. als Code-Kommentar festgehalten.
- **Bekannte Risiken:** Windows-CI und echte Betreiberdatenbank nicht geprüft (Datenbankgröße F5 offen).
- **Nächster sinnvoller Schritt:** P3-02 (Fahrzeugidentität, Dublettenvorschläge mit Bestätigung).

## P2-06 – E-Mail-Suchagenten (.eml) (17.10.2026) · Status: REVIEW

- **Verantwortlicher Agent:** `source-integrations`; zwei QA-Runden `qa-security-reviewer`; Abschluss der dritten Runde (Tests zu K1,
  Doku, PR) Orchestrator, auf Wunsch des Betreibers ohne weitere QA-Runde.
- **Geänderte Dateien:** `wmscout/eingang/email/` (neu: `nachricht.py`, `htmlbaum.py`, `treffer.py`, `kleinanzeigen.py`, `mobilede.py`),
  `wmscout/importer.py` (`importiere_mails`), `wmscout/datenrechte.py` (Frist für Mails), `wmscout/datenbank.py` (vb unbekannt
  überschreibt nichts), `wmscout/schalter.py`, `wmscout/web/api.py` (`POST /api/import/mails`), `scout.py` (`import --mails`),
  `vorlagen/report.html`, `config.yaml`, Tests `test_email_eingang.py`, `test_email_haertung.py`, `test_email_betrieb.py`,
  `nachgebildet_mails.py` (neu), Doku README, QUELLEN (Abschnitt 6), DATENRECHTE, ARCHITECTURE, ADR-037.
- **Implementierte Funktionen:** Suchagent-Mails von Kleinanzeigen und mobile.de als `.eml` einlesen; Links werden nie abgerufen, die
  Adresse wird aus der Anzeigen-ID neu gebildet; Absender, Betreff und Tracking werden nicht gespeichert. Preis nur aus einer eigenen
  Preiszeile; Mails älter als die letzte Beobachtung ändern den Preis nicht (Dateien nach Mail-Datum sortiert). Eine Mail ergänzt
  bekannte Anzeigen nur. Grenzen für Größe, Kopf, MIME-Teile, HTML-Knoten und Ebenen. Löschfrist für eingelesene, nicht erkannte
  und fehlerhafte Mails; unverarbeitete werden gemeldet. Nur Inhaber, Schalter `eingaenge.email` (Standard aus).
- **Tests:** siehe TEST-REPORT (Gesamtsuite vom Orchestrator nachgestellt).
- **Review-Ergebnis:** QA Runde 1 „Freigabe mit Auflagen“ (4× HOCH: Laufzeit, Speicher, falscher Preis) → behoben, gemessen;
  Runde 2 ABLEHNUNG (K1: ältere Mail überschreibt neueren Preis) → in Runde 3 behoben, Test mit Gegenprobe (Altersprüfung aus → rot).
  Runde 3 nicht mehr von der QA nachgeprüft.
- **Bekannte Risiken:** keine echten Mails geprüft (F3); Mail-Layout-Annahmen in QUELLEN.md; Gesuch-/Preisregeln doppelt zu P2-05
  (Backlog P2-05e); Seitenimport hat dieselbe Löschfrist-Lücke für `import/eingelesen/` (Backlog).
- **Nächster sinnvoller Schritt:** echte Beispiel-Mails (F3) einlesen und Parser nachziehen; P2-05e.
## P2-05 – Import per URL + eingefügtem Text, Desktop und Handy (17.10.2026) · Status: REVIEW

- **Verantwortlicher Agent:** Backend `source-integrations`, Oberfläche `scout-ui-engineer`, zwei QA-Runden `qa-security-reviewer`;
  Abschluss (Tests, Doku, PR) Orchestrator. Die dritte Korrekturrunde wurde auf Wunsch des Betreibers ohne weitere QA-Runde beendet.
- **Geänderte Dateien:** `wmscout/eingang/text.py` (neu: Adressprüfung, Bereinigung, Felder, Gesuche), `wmscout/eingang/basis.py`
  (`Lesung.nur_leere_felder`), `wmscout/importer.py`, `wmscout/datenbank.py` (`nur_leere`), `wmscout/web/api.py`
  (`POST /api/import/text`), `wmscout/web/live.py`, `wmscout/web/static/textimport.js/.css` (neu), `mobil.js`, `sw.js` (wm-scout-8),
  `vorlagen/report.html`, `vorlagen/mobil.html`, Tests `test_text_import.py`, `test_text_import_korrektur.py`, `test_text_import_r2.py`,
  `test_text_import_oberflaeche.py` (neu), Doku README, QUELLEN, SOURCES, ROLLEN, DATENRECHTE, ARCHITECTURE, HANDY-APP, ADR-038.
- **Implementierte Funktionen:** Formular „Inserat einlesen (Link + Text)“ auf Desktop und Handy für Inhaber und Mitarbeiter; die
  Adresse wird nie abgerufen, nur Plattform und ID werden daraus gelesen. Kontaktdaten werden vor dem Speichern entfernt.
  Preise nur, wenn sicher erkannt (VB, Preis-Label, allein in einer Zeile) oder vom Nutzer im Formular eingetragen – sonst kein Preis
  und keine Preisänderung, mit Hinweis. Gesuche werden nicht gespeichert. Angaben aus Suchlauf, Seiten- und Mail-Import bleiben
  erhalten; ein Text-Import ergänzt nur Leeres und den Preis. Schalter `eingaenge.text`.
- **Tests:** siehe TEST-REPORT (Gesamtsuite vom Orchestrator nachgestellt).
- **Review-Ergebnis:** QA Runde 1 ABLEHNUNG (K1 falscher Preis aus Fließtext, H1 Regex-Laufzeit 17 s) → behoben; Runde 2 ABLEHNUNG
  (R2-K1 geschätzter Preis überschreibt bestätigten, R2-H1 „24 900“ → 900) → in Runde 3 behoben (Preisfeld, keine geschätzten Preise,
  Tausenderleerzeichen). Runde 3 nicht mehr von der QA nachgeprüft.
- **Bekannte Risiken:** nur nachgebaute Texte; Namen im Fließtext ohne Anker werden nicht erkannt (DATENRECHTE.md); Gesuch- und
  Preisregeln doppelt zu P2-06 (Backlog P2-05e).
- **Nächster sinnvoller Schritt:** P2-06 (E-Mail-Eingang) auf diesen Stand bringen und abschließen.

## P2-04 – Quellen und Eingänge schaltbar (17.10.2026) · Status: REVIEW

- **Verantwortlicher Agent:** Umsetzung `source-integrations`; QA `qa-security-reviewer`; Prüfung und Doku Orchestrator.
- **Geänderte Dateien:** `wmscout/schalter.py` (neu), `wmscout/importer.py` (Quellen vor dem Abruf prüfen, `uebersprungen`,
  Detailabruf nur laufender Quellen), `wmscout/datenbank.py` (`ohne_details` filtert nach Quelle in SQL),
  `wmscout/ereignis_speicher.py` (auch Code-Freigabe der Adapterklasse), `wmscout/web/api.py` (`/api/import` → 409
  `deaktiviert`, Prüfung der Konfiguration beim Start), `wmscout/mandanten.py`, `wmscout/app.py` (Meldung „übersprungen“),
  `scout.py` (`quellen liste|an|aus`, Seitenimport respektiert den Schalter), `vorlagen/report.html` (Warnhinweis bei 409),
  `config.yaml` (Abschnitt `eingaenge`), Tests `test_schalter.py` (31, neu), `test_mandanten.py`, `test_import.py`,
  `test_ereignisse.py`, `test_v4_abgleich.py`, Doku README, QUELLEN.md, ADR-036.
- **Implementierte Funktionen:** Eingänge `seiten`/`text`/`email` in `config.yaml` schaltbar (Standard: an/an/aus), ungültige
  Werte brechen den Start ab (auch je Mandant). Pull-Quellen laufen nur mit Code-Freigabe (Regel 12) und ohne Abschaltung in
  der Tabelle `quellen`; Übersprungenes ist kein Fehler und wird gemeldet. `quellen an` für nicht freigegebene Quellen und
  `quellen aus` für nicht freigegebene Quellen werden abgelehnt (Tabelle unverändert). Keine Schemaänderung.
- **Tests:** `pytest -q` → **940 passed**; `ruff check .` → grün (vom Orchestrator nachgestellt). Gegenproben: 7 nach dem
  QA-Durchgang (F1, F2 ×2, F3, F4 ×2, F9) – alle erkannt, dazu die Gegenproben der ersten Runde.
- **Review-Ergebnis:** QA „Freigabe mit Auflagen“, kein Weg gefunden, auf dem eine nicht freigegebene Quelle abgerufen wird.
  F1 HOCH (`quellen aus` für gesperrte Quelle wirkungslos gespeichert) → abgelehnt mit Meldung; F2 (Mandanten) → Prüfung im
  `Kontext` und in `mandanten.alle`; F3 (Detail-Limit durch gesperrte Zeilen verbraucht) → Filter in SQL; F4 (Ereignis-Eingang
  ohne Code-Freigabe) → zusätzlich Klassenfreigabe, `zugriffsart` wird gesetzt; F6 (Doku zum Standard) → angeglichen;
  F7 → Warnhinweis 15 s; F9 → klare CLI-Meldungen; F8 (Report nennt Übersprungenes nicht) bewusst offen, in ADR-036.
- **Bekannte Risiken:** Warnhinweis im Browser nicht geprüft; Merge-Konflikte mit P2-05 in `api.py`/`scout.py` möglich (kleine
  Blöcke).
- **Nächster sinnvoller Schritt:** P2-05 auf `schalter.eingang_pruefen(cfg, "text")` umstellen, P2-06 Teil 2 (Schalter `email`).

## P2-00 – Eingang-Schnittstelle (17.10.2026) · Status: REVIEW

- **Phase:** 2 (Multi-Quellen-System), freigegeben vom Betreiber am 17.10.2026 („Starte Phase 2“). Betreiberentscheidungen zu
  Phase 2: E-Mails als `.eml` (Thunderbird/Webmail), Import per URL + Text für alle Teammitglieder, eingelesene Mails mit der
  Datenschutz-Frist löschen, Beispiel-Mails folgen (bis dahin Parser-Gerüst mit nachgebildeten Mails).
- **Verantwortlicher Agent:** Analyse `scout-architect`; Umsetzung `source-integrations`; QA-Korrekturen Orchestrator.
- **Geänderte Dateien:** `wmscout/eingang/basis.py` (neu: `Rohdaten`, `Lesung`, `Eingang`, `SeitenEingang`), `wmscout/importer.py`
  (`importiere(lesung, kanal)`, Seitenimport darüber), `wmscout/domaene.py` (Plattformen, Kanäle, Prüfungen),
  `wmscout/ereignisse.py`, `wmscout/ereignis_speicher.py` (Push-Kanäle abgewiesen), `wmscout/datenbank.py` (Docstring),
  Tests `test_eingang.py` (16, neu), `test_ereignisse.py`/`test_v4_abgleich.py` (Testdaten „mobilede“ → „mobile.de“, Ereignisse
  über den freigegebenen Kanal `api`), Doku ADR-035, ARCHITECTURE (Modul, R20 behoben, Diagramm), EREIGNIS-ENGINE, ROADMAP.
- **Implementierte Funktionen:** ein Schreibweg für Push-Eingänge; Plattform/Kanal/Anzeigen-ID werden vor dem ersten Schreiben
  geprüft; Herkunft der Fahrzeugart geht über die `Lesung` mit; Ereignisspeicher nur noch für `api`/`stream`.
- **Tests:** `pytest -q` → **907 passed**; `ruff check .` → grün. Gegenproben: 7 durch den Agenten, 2 durch den Orchestrator
  (Push-Abweisung im Ereignisspeicher, Zeitzone in `Rohdaten`) – alle erkannt.
- **Review-Ergebnis:** QA „Freigabe mit Auflagen“, kein KRITISCH/HOCH. B1 (ADR nicht erzwungen) → erzwungen; B2 (Zeitpunkt)
  → entschieden in ADR-035 Nr. 6, Zeitzone geprüft; B3 (Doku) → nachgezogen; B5/B6 → Kommentar, Test; B4 (ganze Seite wird
  bei unpassender ID abgewiesen) bewusst so, mit Test; B7 (Mehraufwand Dekodierung) nicht gemessen, vernachlässigbar.
- **Bekannte Risiken:** Verhalten mit echten Betreiberdatenbanken nicht geprüft (kein Produktivbestand hier); `mobilede` wurde laut
  Code-Historie nie produktiv geschrieben.
- **Nächster sinnvoller Schritt:** P2-04 (Quellen schaltbar) und P2-05 (URL + Text, Desktop und Handy).

## Phase 1 – Abschluss (17.10.2026) · Status: REVIEW

- **Anlass:** Betreiber „Schließe Phase 1 komplett ab“. Entscheidungen: F9 „Nur 3.13“, F10 „Befehl + einstellbare Frist,
  Standard aus“, F11 „Lesen frei, Schreiben nur zuständig“ (ADR-034).
- **Pakete:** P1-12 (ohne EZ keine Beträge, Besichtigung nur mit manuellem Marktwert), P1-07 (Versionsprüfung beim Speichern
  der Besichtigung, Konfliktdialog in der Handy-App, Planen nach Abschluss → 409), P1-15 (Rollenmatrix `docs/ROLLEN.md`;
  „gekauft“, Suchlauf und Seitenimport nur Inhaber), P1-14a (`scout.py inserat anonymisieren`, Frist
  `datenschutz.inserate_anonymisieren_nach_monaten`), P1-05 (WhatsApp-Zuweisung nicht mehr unter der globalen Sperre; eng
  umgesetzt, siehe ADR-034), P1-08 (`wmscout/domaene.py`, `bewerte_zeilen` ohne Datenbank), P1-09 (`config.local.yaml`,
  Passwort nie als Argument), P1-10 (nur Python 3.13, Lock-Dateien ohne Versionswechsel neu erzeugt), P1-11a/b (Tests für
  `netz.py`, Suchlauf, Auto-Suche, Mail; die Auto-Suche beendet sich bei einem Fehler nicht mehr still).
- **Unabhängige QA-Prüfung** (`qa-security-reviewer`): Freigabe mit Auflagen, kein KRITISCH. Behoben: N1 (HOCH, Ankauf eines
  Inserats ohne EZ plante mit 0 €), N2 („gekauft“ verlassen nur Inhaber), Q6/N3 (Weiterleitung nach Login – serverseitig, der
  bisherige Test prüfte nur eine Zeichenkette), Q15 (ICS), Q18 (Kommentar), N4/N5/N8–N10 (Frist auch nach Seitenimport und beim
  Start, Umfang wie Widerruf, robust gegen gesperrte Dateien und kaputtes JSON, Prüfung in der Transaktion), N6 (Termin
  verschieben ohne Versionskonflikt), N11 (null statt 0), N12–N14, N16, Q11 (Diagnose-Rohseiten mit Frist), P1-14b (keine
  abgeschlossenen Besichtigungen und keine Unterschriften auf dem Gerät).
- **Keine Schemaänderung**, keine Migration.
- **Eigene Fehler:** Die Ankaufsplanung ohne EZ (N1) und die Weiterleitung (Q6, fälschlich als erledigt angenommen) hätte ich
  selbst prüfen müssen. Ein Klickskript fing zunächst die eigene Login-Seite ab (Muster passte auf den Abfrageparameter). Nach P1-15 lief die Gesamtsuite zunächst nicht; drei ältere Tests ließen einen Mitarbeiter „gekauft“
  setzen bzw. importieren und wurden angepasst (eigener Commit). Zwei Gegenproben waren zunächst wirkungslos (eine Prüfung,
  die schon anderswo greift; ein KeyError statt echter Fehlleitung) und wurden ersetzt.
- **Tests:** siehe TEST-REPORT.
- **Nicht geprüft:** Windows-Installer mit vorhandener 3.12-Umgebung (nur CI mit 3.13), Betrieb mit echter WhatsApp-/SMTP-
  Verbindung, Safari/iOS.

## Phase G2 – Mandantenfähigkeit (17.10.2026) · Status: REVIEW

- **Anlass:** Betreiber „Phase G“ / „Beides nacheinander“ (G0, dann Mandanten), nach Merge von G1. Entscheidungen ADR-033:
  getrennte Datenbanken je Mandant statt Mandanten-Spalte, Auswahl allein über den Hostnamen.
- **Geändert/neu:** `wmscout/mandanten.py` (neu: Konfiguration je Mandant, erzwungene Pfade, nicht geerbte Adresse/Versandwege,
  Prüfung eindeutiger Hostnamen, Anlegen), `wmscout/app.py` (Handler wählt Kontext nach Host, unbekannt → 403;
  `erstelle_server_mandanten`, `starte_mandanten`), `scout.py` (`--mandant`, `app --mandanten [--lokal]`,
  `mandant anlegen|liste|nutzung`), `config.yaml` (`mandanten.ordner`), `.gitignore` (`mandanten/`), `docs/MANDANTEN.md` (neu),
  Tests `test_mandanten.py` (6).
- **Keine Schemaänderung**, keine Migration, Einzelbetrieb unverändert.
- **Tests:** siehe TEST-REPORT, `ruff` grün. Gegenprobe an 6 Schutzstellen – alle erkannt (eine erste Fassung der Gegenprobe
  „127.0.0.1 immer erreichbar“ scheiterte nur an einem KeyError und wurde durch eine echte Fehlleitung ersetzt). Windows-CI fand
  pfadtrennerabhängige Testannahmen (`/` statt `\\`); Pfade werden jetzt mit `Path` gebildet und so verglichen.
- **Nicht geprüft:** Betrieb hinter echtem Reverse-Proxy mit mehreren Hostnamen, Browser-Klicktest (keine Oberflächenänderung),
  Last mit mehreren Mandanten.

## Phase G1 – Echtzeit per SSE und Nutzungszähler (16.10.2026) · Status: REVIEW

- **Anlass:** Fortsetzung „Phase G“ (Betreiber: „G1 weitermachen“; Entscheidungen „Live per SSE“, „Nur Nutzungszähler“), ADR-032.
- **Geändert/neu:** `wmscout/web/live.py` (neu: Ereignisse im Speicher, Grenzen, SSE-Format), `wmscout/web/api.py` (`/api/ereignisse`,
  Meldung nach erfolgreichem POST, `/api/nutzung`), `wmscout/app.py` (Meldung am Suchlauf-Ende, Kontext am Handler),
  `wmscout/web/static/live.js` (neu), `vorlagen/anfragen.html`, `ankaeufe.html`, `haendler.html`, `report.html` (Live nachladen,
  Abfragen pausiert solange verbunden), `wmscout/nutzung.py` (neu), `scout.py` (`nutzung`), `config.yaml` (`app.live_max_*`),
  Tests `test_live.py` (7).
- **Tests:** siehe TEST-REPORT, `ruff` grün, `node --check live.js` ok. Gegenprobe an 7 Schutzstellen – alle erkannt.
  Browser-Klicktest: Notiz eines Kollegen erscheint in `/anfragen` nach 0,44 s, neue Auktion im Händlerportal (390 px) nach
  0,8 s, fremdes Gebot nach 0,45 s (vorher bis zu 20 s bzw. gar nicht), 0 JS-Fehler, 0 CSP-Verstöße. Zwei eigene Fehler im
  Klickskript (wartete auf „Netz ruhig“, das mit offener SSE-Verbindung nie eintritt; Countdown statt Gebot als Änderung erkannt).
- **Nicht geprüft:** Betrieb hinter echtem Reverse-Proxy (Pufferung), Safari/iOS, 40 gleichzeitige Verbindungen (Last).

## Phase G0b – Audit-Protokoll, Leerlauf, Rechte je Ankaufsschritt (16.10.2026) · Status: REVIEW

- **Anlass:** Fortsetzung „Phase G“ (Betreiber: G0 → Mandanten nacheinander, ohne Zwischenfreigabe); Restpunkte aus ADR-030,
  die Phase F voraussetzten. Entscheidungen ADR-031.
- **Geändert/neu:** `wmscout/migrationen.py` (v10: `audit`, `sitzungen.zuletzt`), `wmscout/audit.py` (neu: Einordnung,
  Speicher mit eigener Verbindung), `wmscout/web/api.py` (Protokoll nach jeder Antwort, `/api/audit` nur Inhaber, Rechte je
  Ankaufsschritt, Dokumente in Sandbox/PDF als Download), `wmscout/team.py` (Leerlauf-Zeitlimit), `scout.py` (`audit`),
  `config.yaml` (`app.sitzung_leerlauf_stunden`), Tests `test_audit.py` (6), Migrationstests auf v10.
- **Behoben nebenbei:** Test-Hilfe `versionen()` sortierte Schemaversionen als Text (10 vor 2).
- **Erster Ansatz verworfen:** Audit-Eintrag über die gemeinsame Verbindung – bei gesperrter Datenbank blieb kurz eine
  Transaktion offen (drei bestehende Sperr-Tests schlugen an). Jetzt eigene Verbindung im Autocommit. Zweiter Befund (Windows-CI):
  Eintrag nach dem Senden lief parallel zum nächsten Schreibzugriff des Tests („database is locked“) – jetzt wird die Antwort
  zwischengespeichert und erst nach dem Audit-Eintrag gesendet; Test prüft den Eintrag ohne Warten (Gegenprobe erkannt).
- **Tests:** siehe TEST-REPORT, `ruff` grün. Gegenprobe an 6 Schutzstellen – alle erkannt; eine siebte (404 für fehlenden
  Ankauf) war wirkungslos, weil `AnkaufSpeicher.lade` schon 404 meldet – die doppelte Prüfung wurde entfernt.
- **Nicht geprüft:** Browser-Klicktest (keine Oberflächenänderung außer Download-Kopfzeilen), Safari/iOS, Verhalten bei sehr großem
  Audit-Bestand (Index auf Zeitpunkt und Objekt vorhanden).

## Phase G0 – Voraussetzungen für Skalierung (16.10.2026) · Status: REVIEW

- **Anlass:** Betreiber „Phase G“, Entscheidung „Beides nacheinander“ (G0 Voraussetzungen, dann Mandanten), SSE, nur
  Nutzungszähler, keine konkrete API-Quelle (ADR-030). Sicherheitsprüfung durch `qa-security-reviewer` (nur lesend):
  interner Betrieb mit Auflagen vertretbar, öffentlicher/mandantenfähiger Betrieb abgelehnt.
- **Geändert/neu:** `wmscout/web/sicherheit.py` (neu: Login-Bremse, Sicherheits-Header), `wmscout/web/api.py` (Login als eigener
  Ablauf, Host-Prüfung vor dem Lesen, Längenprüfung, `ist_lokal` ohne Proxy-Köpfe, Secure-Cookie, Bearbeiterrecht für Anfragen,
  Widerruf-Route, Eingabegrenzen Foto/Adresse), `wmscout/app.py` (kein Versionskopf, Zeitlimit, abgebrochene Verbindungen
  ohne Traceback), `wmscout/team.py` (gleiche Rechenzeit, EXIF-Bereinigung), `wmscout/verkauf.py` + `wmscout/datenrechte.py`
  (Widerruf), `wmscout/deal.py` (Freitexte ohne Kontakt), `wmscout/quellen/api_rahmen.py` (neu), `wmscout/quellen/basis.py`
  + Kleinanzeigen-Parser (nur http(s)-Links), `wmscout/benachrichtigung.py` (Nummern maskiert, keine Antworttexte im Log),
  `scout.py` (rotierendes Log, `anfrage widerruf`), `wmscout/web/static/sw.js` (Positivliste, Leeren bei 401),
  `vorlagen/login.html` (Weiterleitung nur gleiche Herkunft), `vorlagen/report.html`, `vorlagen/anfragen.html`
  (Widerruf-Knopf), `config.yaml` (`app.login_*`, `vertrauter_proxy`, `nur_https`), CI-Job pip-audit (nicht blockierend),
  `docs/DATENRECHTE.md`, `docs/PILOTBETRIEB.md` (neu), Tests `test_sicherheit.py` (17), `test_datenrechte.py` (6),
  `test_api_quellen.py` (7).
- **Bewusst nicht geändert:** Notizen bleiben für das ganze Team frei (ein Versuch, sie an den Bearbeiter zu binden, brach den
  bestehenden Test „Notizen bleiben frei“ und wurde zurückgenommen – Betreiberentscheidung). Lesen bleibt firmenweit (G2).
- **Tests:** siehe TEST-REPORT, `ruff` grün, `node --check sw.js` ok, `pip-audit` lokal: keine bekannten Schwachstellen.
  Gegenprobe an 9 Schutzstellen – alle erkannt. Ein sporadischer Traceback im Testlauf (Gegenseite schließt nach früher 400)
  ist behoben.
  Browser-Klicktest (Anmeldung über die Login-Seite → Auktion starten → Widerruf-Knopf; fremde Weiterleitung nach Login bleibt
  auf `/m`): bestanden, 0 JS-Fehler, 0 CSP-Verstöße.
- **Nach Merge von Phase F (PR #16):** Konflikte in `web/api.py` und `anfragen.html` zusammengeführt (beide Seiten behalten,
  Längenprüfung aus G0). Widerruf wird bei **jedem** Ankaufsvorgang verweigert, auch storniert (Kaufunterlagen, Besichtigung
  gehört zum Vorgang – Einzelfall klären). Vertragsfotos verlieren EXIF/GPS. Zwei Tests ergänzt (Besichtigung der Anfrage
  geschwärzt, Widerruf mit Ankauf); Gegenprobe 3 weitere Schutzstellen erkannt; Klicktest auf dem Merge-Stand wiederholt.
- **Nicht geprüft:** Betrieb hinter echtem Reverse-Proxy, Safari/iOS (Service Worker).

## Phase F – Besichtigung und Abwicklung (16.10.2026) · Status: REVIEW

- **Anlass:** Betreiber „Phase F“. 3.0-Analyse: Fahrzeugzustand, Verhandlung, Übergabe, Kaufvorgang und Ergebnisvergleich;
  Erfolgskriterium: nachvollziehbarer Weg vom Gebot zum abgeschlossenen Ankauf. Entscheidungen per Rückfrage (ADR-029):
  Handy-Besichtigung für Verkaufsanfragen öffnen, gekaufte Inserate automatisch als Vorgang, Vertragsmuster zum Ausdrucken,
  Vorgang bis zum Verkauf mit Vergleich. Umgesetzt vom Orchestrator ohne Subagenten.
- **Geändert/neu:** `wmscout/migrationen.py` (v9: `ankaeufe`, `ankauf_kosten`, `ankauf_verlauf`, `ankauf_dokumente`,
  `besichtigungen.anfrage_id`), `wmscout/ankauf.py` (neu: Grundlage einer Anfrage-Besichtigung, Plan, Schritte, Dokumente, Weg),
  `wmscout/bewertung/ergebnis.py` (neu, rein: Plan gegen Ist, Übersicht), `wmscout/team.py` (`besichtigung_anlegen` mit Anfrage),
  `wmscout/web/api.py` (Rechte für Anfrage-Besichtigungen, Abschluss legt Vorgang an, Routen `/ankaeufe`, `/api/ankauf/…`, Vertrag,
  Dokumente), `vorlagen/ankaeufe.html` und `vorlagen/vertrag.html` (neu), `vorlagen/anfragen.html`, `vorlagen/protokoll.html`,
  `vorlagen/report.html` (Link), `wmscout/web/static/mobil.js`, `tests/test_ankauf.py` (neu, 8); Migrationstests auf v9.
- **Tests:** siehe TEST-REPORT, `ruff` grün. Gegenprobe an 18 Schutzstellen – alle erkannt. Browser-Klicktest Anfrage → Besichtigung
  planen → Handy-Besichtigung (390 px, Unterschriften) → Vorgang → Vertragsmuster → Vertrag → Übergabe → Kosten → Verkauf → Plan/Ist:
  bestanden, 0 JS-Fehler. Unterwegs: Klickskript scrollte nicht zu den Unterschriftsfeldern (korrigiert); Ist-Gewinn wurde centgenau
  angezeigt – jetzt auf 50 € gerundet.
- **Nicht geprüft:** Windows-CI (folgt im PR), Safari/iOS, Offline-Abschluss (wie bisher: Abschluss braucht Netz).

## Phase E – Deal Intelligence (16.10.2026) · Status: REVIEW

- **Anlass:** Betreiber „Phase E“. 3.0-Analyse: Gewinnkalkulation und Max-EK unmittelbar neben dem Gebotsfeld; Erfolgskriterium:
  jede Kalkulation mit Annahmen und Unsicherheit reproduzierbar. Entscheidungen per Rückfrage (ADR-028): Standorte und Team sehen
  die volle Kalkulation (hebt ADR-026 Nr. 4 für Max-EK auf), Provision als Prozent vom Zuschlag (Standard 2 %).
  Umgesetzt vom Orchestrator ohne Subagenten.
- **Geändert/neu:** `wmscout/bewertung/kalkulation.py` (neu, rein: Szenarien, Max-EK inkl. Provision, Korridor, Risiko, Annahmen,
  eingefrorene Eingabe), `wmscout/bewertung/rechner.py` (optionaler Stichtag, ohne Angabe unverändert), `wmscout/deal.py` (neu:
  Eingabe je Anfrage/Standort, speichern, nachrechnen), `wmscout/migrationen.py` (v8 `kalkulationen`, nur anfügbar),
  `wmscout/web/api.py` (Kalkulation für Standorte und Team, Gebot + Kalkulation in einer Transaktion), `wmscout/web/static/kalkulation.js`
  (neu, gemeinsame Anzeige), `vorlagen/haendler.html`, `vorlagen/anfragen.html`, `scout.py` (`kalkulation pruefen`), `config.yaml`
  (`kalkulation.provision_prozent`), `tests/test_deal.py` (neu, 13); Migrationstests auf v8.
- **Nebenbei behoben:** `verkauf.als_fahrzeug` verlor die PLZ des Verkäufers (überschrieben aus dem leeren Ort) – Verkaufsanfragen
  rechneten seit Phase B immer mit der Transportpauschale statt nach Entfernung. Bewertungen von Anfragen ändern sich dadurch.
- **Tests:** siehe TEST-REPORT, `ruff` grün. Gegenprobe an 14 Schutzstellen – alle erkannt (Stichtag-Test erst nach Verlegung des
  Test-Stichtags in ein anderes Jahr aussagekräftig). Browser-Klicktest Team rechnet/speichert/rechnet nach → Auktion → Standort
  sieht Kalkulation live zum Betrag (Handybreite) → Gebot speichert Kalkulation → Team rechnet sie nach: bestanden, 0 JS-Fehler.
  Zwei eigene Fehler im Klickskript (Selektor) bzw. Test (Entfernung) korrigiert; Spaltenreihenfolge gespeicherter Kalkulationen behoben.
- **Nicht geprüft:** Windows-CI (folgt im PR), Safari/iOS, Antwortzeiten mit großer Datenbank (jede Kalkulation liest alle Vergleichsangebote).

## Phase D – Demo-Auktionssystem (16.10.2026) · Status: REVIEW

- **Anlass:** Betreiber „Phase D fertigstellen“. Erfolgskriterium der 3.0-Analyse: gleichzeitige Gebote führen zu genau einem
  gültigen Ergebnis. Standardwerte ohne Rückfrage, alle in `config.yaml` (Abschnitt `auktion`) änderbar (ADR-027).
  Umgesetzt vom Orchestrator ohne Subagenten.
- **Geändert/neu:** `wmscout/migrationen.py` (v7: `auktionen`, `gebote`, `auktion_protokoll`, Trigger „nur anfügbar“),
  `wmscout/auktion.py` (neu: Zustandsmaschine, atomares Gebot, Verlängerung, Abschluss beim Zugriff, Hash-Kette),
  `wmscout/web/api.py` (Routen Inhaber/Händler, `AuktionsFehler` → HTTP), `vorlagen/haendler.html` (Bieten mit Countdown und
  Wiederholungs-ID), `vorlagen/anfragen.html` (Starten, Abbrechen, Zuschlag/kein Zuschlag, Protokoll prüfen), `scout.py`
  (`auktion liste|pruefen`), `config.yaml`, `tests/test_auktion.py` (neu, 18), `tests/prozess_helfer.py` (`bieter`);
  Migrationstests auf v7. Nebenbei: abgeschnittene Phase-B-Überschrift in diesem Protokoll repariert.
- **Tests:** `pytest -q` siehe TEST-REPORT, `ruff` grün. Wettlauf mit 4 echten Prozessen × 8 Runden und 3 Threads × 6 Runden:
  je Runde genau ein angenommenes Gebot, Protokoll gültig. Gegenprobe an 13 Schutzstellen – alle erkannt (die Ende-Prüfung
  im Gebot erst nach einem zusätzlichen Test, weil der vorgelagerte Abschluss sie verdeckte). Browser-Klicktest Inhaber startet
  → zwei Standorte bieten (Handybreite) → Überboten-Hinweis → Protokoll prüfen → Zuschlag: bestanden, 0 JS-Fehler.
- **Nicht geprüft:** Windows-CI (folgt im PR), Safari/iOS, Last mit vielen gleichzeitigen Bietern über das Netz.

## Phase C – Händlerportal v1 für eigene Standorte (16.10.2026) · Status: REVIEW

- **Anlass:** Betreiber „Phase C“; Entscheidungen per Rückfrage (ADR-026): eigene Standorte, Zustimmung Verkäufer + Freigabe
  Inhaber, anonymisiert mit Preisvorstellung, erst intern. Umgesetzt vom Orchestrator ohne Subagenten.
- **Geändert/neu:** `wmscout/migrationen.py` (v6), `wmscout/haendler.py` (neu), `wmscout/verkauf.py` (Weitergabe, Freigabe,
  Interessen), `wmscout/team.py` (Rolle `haendler`, Händler nicht in Team-Listen), `wmscout/datenbank.py` (Team-Zähler ohne
  Händler), `wmscout/web/api.py` (Positivliste, Routen), `vorlagen/haendler.html`, `vorlagen/standorte.html` (neu),
  `vorlagen/verkaufen.html`, `vorlagen/anfragen.html`, `scout.py` (`standort …`, `nutzer anlegen --standort`), `config.yaml`
  (Einwilligungsversion), Tests `tests/test_haendler.py` (neu, 12); Migrationstests auf v6, Zeilenvergleich nur über die
  vorher vorhandenen Spalten (neue leere Spalten sind erlaubt).
- **Tests:** `pytest -q` 765 bestanden, `ruff` grün. Gegenprobe an 6 Schutzstellen (Positivliste, Standortprüfung,
  anonyme Positivliste, Zustimmung des Verkäufers, Maskierung im Freitext, nur Inhaber gibt frei) – alle erkannt.
  Zwei eigene Testfehler unterwegs (Kurzschluss mit `or`, Weiterleitung statt 401 bei Dateien) korrigiert.
  Browser-Klicktest Ablauf Erfassen → Freigeben → Standort prüfen → Händler sieht anonym → Interesse: bestanden, 0 JS-Fehler.
- **Nicht geprüft:** Windows-CI (folgt im PR), Safari/iOS, externe Händler (nicht Teil von v1).

## Phase B – Verkäuferportal v1, intern (15.10.2026) · Status: REVIEW

- **Anlass:** Betreiber: „mache Phase B das Verkäuferportal“; Entscheidungen per Rückfrage: erst intern, grobe Spanne,
  Preisvorstellung freiwillig (ADR-025). Umgesetzt vom Orchestrator ohne Subagenten.
- **Geändert/neu:** `wmscout/migrationen.py` (Schema v5), `wmscout/verkauf.py` (neu: Prüfung, Rechner-Sicht, Spanne,
  Speicher), `wmscout/team.py` (`bild_endung` gemeinsam), `wmscout/web/api.py` (Seiten `/verkaufen`, `/anfragen`,
  JSON-API, Fotos), `vorlagen/verkaufen.html`, `vorlagen/anfragen.html` (neu), Links in Desktop- und Handy-App,
  `config.yaml` (`verkaeuferportal`), Tests `tests/test_verkauf.py` (neu, 28); Versionstests auf v5 angepasst
  (`test_migration.py`, `test_ereignisse.py`; Paralleltest prüft jetzt allgemein „jeder Schritt genau einmal“).
- **Tests:** `pytest -q` 753 bestanden, `ruff` grün; Gegenprobe an 4 Schutzstellen (Spannen-Sicherheit, Fotopfad,
  Einwilligung nur als echtes `true`, kein Max-EK in der Antwort) – die Fotopfad-Probe fiel zuerst durch, Test ergänzt,
  danach alle 4 erkannt. Browser-Klicktest (Chromium, 400×860): Pflichtfeld-Meldungen, Assistent mit 2 Fotos, Referenz,
  Spanne, Team-Ansicht mit Fotos/Übernehmen/Status/Verlauf, 0 JS-Fehler (Skript nicht im Repository).
- **Nicht geprüft:** öffentlicher Betrieb (bewusst nicht gebaut), Safari/iOS, Windows-CI (folgt im PR).
- **Offen (Betreiber):** Einwilligungstext und Datenschutzhinweis rechtlich prüfen; Widerruf/Löschung; Freigabe B4.

 + P1-06 „gesendet ✓“ (15.10.2026) · Status: REVIEW

- **Anlass:** Betreiber „ja, mach T2“. Grundlage: nicht committeter Entwurf des am Wochenlimit abgebrochenen T2-Agenten
  (Status `vorbereitet`, Desktop-HTML/CSS, Server-Anpassungen; `.bat`-Änderungen waren nur Zeilenenden und wurden verworfen).
  Fertiggestellt vom Orchestrator ohne Subagenten.
- **Ergänzt:** Desktop-JavaScript für Badges, Zähler, Filter „Wer“, Übernehmen/Abgeben/Zuweisen/Erzwingen, Team-Stand
  jede Minute; Team-Code nur bei aktivem Team im HTML (statischer Bericht bleibt ohne Team-Begriffe); Handy-App: Badges,
  Filter „Wer“, Team-Knöpfe, „gesendet ✓“, Anschreiben setzt nur noch `vorbereitet` und öffnet die Anzeige erst nach 200
  (vorher setzte die Handy-App sofort „kontaktiert“); `sw.js`-Version erhöht; Filter „Anschreiben bereit“ (Desktop und
  `/api/fahrzeuge`) behält „Text kopiert“.
- **Fehler unterwegs:** Browser-Klicktest fand, dass „Text kopiert“-Karten aus dem Standardfilter verschwanden („gesendet ✓“
  unerreichbar) – behoben. Ein bestehender Test (`test_fehler_mitten_in_der_transaktion…`) setzte das alte Verhalten voraus
  (Nachfassen = Kontakt); angepasst, prüft den Rollback weiterhin echt.
- **Tests:** `pytest -q` 725 bestanden, `ruff` grün; neu `tests/test_team_oberflaeche.py` (8, inkl. `node --check` der
  ausgelieferten Skripte). Browser-Klicktests (Chromium, Playwright; Desktop und Handy 390×844) mit drei Nutzern:
  Übernehmen, Sperre für Kollegen, Filter „Frei“, Anschreiben → „gesendet ✓“ → kontaktiert, Badges beim Kollegen,
  keine JavaScript-Fehler. Die Klickskripte liegen nicht im Repository (nicht Teil der CI).
- **Nicht geprüft:** Safari/iOS (Zwischenablage nach Serverantwort), Windows-CI (folgt im PR).

 `anzeigen` ↔ v4 gleich halten (15.10.2026) · Status: REVIEW

- **Anlass:** 3.0-Analyse, P0 „Datenmodell vereinheitlichen“; Betreiber: „mach weiter“. Ohne Subagenten umgesetzt.
- **Geänderte Dateien:** `wmscout/datenbank.py` (`spiegle_inserat`, `verknuepfe_inserat`, `gleiche_v4_ab`,
  `schreibe_anzeige`, `speichere_treffer` mit `kanal` unter `BEGIN IMMEDIATE`), `wmscout/ereignis_speicher.py`
  (Transaktion über `Datenbank.transaktion`, Zeile in `anzeigen`), `wmscout/importer.py` (Seitenimport = Kanal `manuell`),
  Tests `tests/test_v4_abgleich.py` (13), Doku ADR-024, ROADMAP, ARCHITECTURE (Versionsplan nachgeführt), EREIGNIS-ENGINE.
- **Tests:** `pytest -q`: 717 bestanden (Linux, inkl. PR-#9-Stand); `ruff check .` grün. Gegenprobe: Spiegeln aus (6
  Fehlschläge), Ereignis → App aus (5), Kollisionsschutz aus (1), Abgleich beim Öffnen aus (2), Änderungserkennung aus (2).
- **Fehler unterwegs:** Abgleich lief im Konstruktor vor `_tiefe` – von den neuen Tests gefunden, behoben.
- **Nicht geprüft:** Windows-CI (folgt im PR); Laufzeit des Abgleichs mit sehr großem Altbestand.

: WAL und Sperr-Wartezeit (14.10.2026) · Status: REVIEW

- **Anlass:** Betreiber-Analyse „Wohnmobil-Scout 3.0“, Vorschlag erster PR `claude/phase1-db-parallelzugriff`
  (Ereigniseingang, Browser-App und Hintergrundläufe nebeneinander). Ohne Subagenten und ohne Warteschleifen umgesetzt.
- **Geänderte Dateien:** `wmscout/datenbank.py` (`_setze_journal`, `wal_aktiv`, `STANDARD_WARTEZEIT` 10 s),
  `wmscout/sicherung.py` (Sicherung im Modus DELETE, Checkpoint-Prüfung vor Wiederherstellung), `wmscout/app.py`,
  `scout.py`, `config.yaml` (`ausgabe.wal`), Tests `tests/test_parallelzugriff.py` (neu), `tests/prozess_helfer.py`,
  `tests/test_sicherung.py` (Dateivergleich ignoriert die SQLite-Arbeitsdateien `-wal`/`-shm`).
- **Tests:** `pytest -q`: 684 bestehende + 12 neue grün; `ruff check .` grün. Gegenproben (je Änderung einmal
  zurückgebaut): ohne WAL 5 Fehlschläge, ohne DELETE-Sicherung 1, ohne Checkpoint-Prüfung 1 – alle drei erkannt.
- **Windows-CI (PR #9, 1. Lauf):** 695 von 696 grün; `test_m2_reste_der_alten_datenbank_…` schrieb eine erfundene `-shm`
  neben die WAL-Datenbank, die Windows sperrt. Korrigiert: der Test stellt den Altfall ausdrücklich im Modus DELETE nach.
- **Nicht geprüft:** Datenbank auf Netzlaufwerk; Laufsperre (P1-04, offen).
- **Nachtrag P1-04 Laufsperre (15.10.2026, gleicher PR):** `wmscout/laufsperre.py` (Dateisperre des Betriebssystems),
  eingebunden in `Suchlauf.starte` (App/Auto-Suche), `scout.py lauf` und `sicherung.wiederherstellen`. Tests
  `tests/test_laufsperre.py` (8, u. a. echter zweiter Prozess, Kill gibt frei, echter Aufruf `scout.py lauf`).
  Gegenprobe: jede der vier Einbindungen einmal entfernt – jeweils 1 Test schlägt an. Erster Testentwurf hing (getöteter
  Hilfsprozess blockierte ein Event); korrigiert, der Kill-Test nutzt kein Event mehr.
- **Offen:** Verbindung `anzeigen` ↔ v4-Tabellen (eigener PR); Phasen A–G der 3.0-Analyse brauchen je eigene Freigabe.

## Phase 2 – Team-Übersicht (14.10.2026)

### T1 – Team-Übersicht Kern und API · Status: REVIEW

- **Anlass:** Betreiberwunsch „auf Masse gehen und trotzdem den Überblick behalten auch unter den Kollegen“.
  Plan: `scout-architect` (Freigabe mit Auflagen); Betreiber-Standards: Reservierung 2 Tage, nur Inhaber erzwingt/
  weist zu, „gesendet ✓“ zählt (P1-06, mit T2).
- **Verantwortliche Agenten:** `scout-architect` (Plan), `scout-data-engineer` (Umsetzung, Korrekturrunde 1),
  `qa-security-reviewer` (Runde 1), Orchestrator (Doku, ADR-023).
- **Zweig/Commits:** `claude/phase2-team-kern`: 33defb1 (Umsetzung), e91b81d (Merge mobile.de), Korrekturrunde 1.
- **Geänderte Dateien:** `wmscout/bearbeitung.py` (neu), `wmscout/datenbank.py`, `wmscout/team.py`,
  `wmscout/web/api.py`, `wmscout/bewertung/auswertung.py` (`dubletten_ids` ohne Bewertung), `wmscout/ausgabe.py`,
  `wmscout/app.py`, `scout.py` (`status --nutzer`), `wmscout/web/static/sw.js`, `config.yaml` (`team`), Tests
  `tests/test_team_bearbeitung.py`, `tests/test_team_korrektur.py`, `tests/prozess_helfer.py`.
- **Implementierte Funktionen:** siehe ADR-023; Fehlerantworten mit `grund` (`csrf`, `recht`, `zugriff`,
  `konflikt`, `belegt`) für T2; gesperrte Datenbank → 503 statt 500, keine offene Transaktion.
- **Tests:** `pytest -q -p no:cacheprovider`, `ruff check .`, `node --check sw.js`; Nebenläufigkeit mit zwei
  Datenbank-Objekten und zwei Prozessen; QA-Skripte (Wettlauf 4 Prozesse, Nebenwege, Sperre, Dubletten mit mobile.de,
  Regression ohne Nutzer, Performance); Mutationsproben.
- **Testergebnis (Orchestrator):** **658 passed**, ruff grün. Agent: QA-Wettlauf 43 Runden 0 Abweichungen;
  `/api/status` mit Team bei 3 000 Inseraten 16,1 s → 0,2 s (10 Aufrufe). Korrektur: Hier stand zunächst
  „29 Mutationen erkannt“; die gespeicherte Ergebnisdatei belegte nur 24 von 29 (QA-Runde 2, Q-M2). Belegter Stand
  nach Korrekturrunde 2: **62 von 63** erkannt (Datei `/tmp/claude-0/team3/mutation_ergebnis.txt`, volle Suite je
  Mutation); nicht erkannt nur eine gleichwertige Mutante (Reihenfolge innerhalb einer Transaktion).
- **Review-Ergebnis:** QA-Runde 1 (e91b81d): FREIGABE MIT AUFLAGEN – Atomarität, Rechte, CSRF, Einzelplatz ok;
  offen H1 (Besichtigung umgeht Reservierung), H2 (Verhandlung/Besichtigung ohne Übernahme), H3 (Doku), M1–M5,
  N1–N7 → Korrekturrunde 1 bearbeitet (M4/N5 → T2). Nachprüfung steht aus.
- **QA-Runde 2 (f16943d): FREIGABE MIT AUFLAGEN** – H1/H2/M1–M3/M5 bestätigt behoben; neu Q-H1: über eine
  Besichtigung ohne Zuständigen konnte sich ein Mitarbeiter selbst eintragen und ein fremdes Fahrzeug auf „gekauft“
  setzen. Korrekturrunde 2: Zuständigkeit setzen nur Inhaber oder Bearbeiter; Besichtigungen fremd gehaltener
  Inserate ohne Zuständigen sind für Mitarbeiter nur lesbar; Erzwingen bei Verhandlung/Besichtigung übernimmt
  wirklich und wird nur bei echter Änderung protokolliert; Besichtigung anlegen/abschließen in EINER Transaktion;
  fehlende Tests ergänzt. **678 passed.**
- **Entscheidungen (Orchestrator):** Der zuständige Besichtiger darf beim Abschluss den Status setzen (sonst könnte
  er seine Besichtigung nicht abschließen); eintragen dürfen ihn nur Inhaber oder Bearbeiter des Fahrzeugs. Erzwingen/Zuweisen scheitert an einer
  kontaktierten Dublette eines anderen (409, erst dort zuweisen).
- **Bekannte Risiken:** Bisherige Oberflächen werten 409 nicht aus (M4) → Team-Betrieb erst mit T2; bei gesperrter
  DB warten Anfragen bis 5 s; Zeitumstellung (naive Ortszeit) bis 1 h Abweichung beim Ablauf; Windows/echte Browser
  nicht geprüft.
- **Nächster sinnvoller Schritt:** QA-Nachprüfung, PR; danach T2 (Oberfläche) mit P1-06.


## Phase 2 (vorgezogen) – mobile.de-Seiten einlesen (14.10.2026)

### P2-05b – mobile.de: gespeicherte Such- und Anzeigenseiten einlesen · Status: REVIEW

- **Anlass:** Betreiberwunsch „auf Masse gehen“, Beispielseiten von mobile.de geliefert (3 Such-, 3 Anzeigenseiten;
  nicht im Repo).
- **Verantwortliche Agenten:** `source-integrations` (Umsetzung, Korrekturrunde 1), `qa-security-reviewer` (Runde 1),
  Orchestrator (Doku, ADR-022).
- **Zweig/Commits:** `claude/phase2-mobilede` (Worktree): 45ae636 (Umsetzung), 2ce4649 (Merge Stand PR #4),
  Korrekturrunde 1 (dieser Commit).
- **Geänderte Dateien (Auswahl):** `wmscout/quellen/mobilede/` (neu), `wmscout/eingang/seiten.py`,
  `wmscout/importer.py`, `wmscout/normalisierung/geo.py` (Ausland), `wmscout/bewertung/auswertung.py`/`anschreiben.py`
  (Ausland-Hinweis, Anbieter unbekannt), `wmscout/datenbank.py` (`gewerblich` NULL = unbekannt), `wmscout/web/api.py`
  (Bindestrich-IDs), `vorlagen/report.html`, `wmscout/web/static/mobil.js` (Hinweise je Plattform), `README.md`,
  Tests `tests/test_mobilede.py`, `tests/test_ausland.py`, Fixtures `tests/seiten/mobilede/` (frei erfunden).
- **Implementierte Funktionen:** mobile.de-Seiten im selben `import/`-Ordner; IDs `md-<Nummer>`, `quelle=mobile.de`;
  privat/gewerblich/unbekannt; Kategorie als bestätigte Art (ADR-022); Pkw-Seiten werden abgewiesen; Auslandsorte
  ohne Entfernung, Ampel höchstens gelb, Brief ohne Betrag; keine Telefonnummern, seller-IDs, Händlernamen, Tracking.
- **Tests:** `pytest -q -p no:cacheprovider`, `ruff check .`, `node --check`, Mutationsproben, Lauf mit 6 echten Seiten.
- **Testergebnis (Orchestrator):** **570 passed**, ruff grün, `node --check` ok. Agent: 24 Mutanten erkannt;
  6 echte Seiten: 65 Inserate (24 privat, 41 gewerblich), 55 Arten bestätigt, 2 Auslandsorte mit Hinweis.
- **Review-Ergebnis:** QA-Runde 1 (2ce4649): ABLEHNUNG ohne KRITISCH – Parser 0 Abweichungen auf 65 Inseraten,
  Kleinanzeigen bitgleich, keine Datenlecks; aber H1 (Handy-App 404 bei `md-`-IDs), H2 (Fixtures mit echten
  Merkmalskombinationen – liegen in 45ae636/2ce4649 auf GitHub; Squash-Merge empfohlen), H3 (Auslandsorte →
  falsche/fehlende Entfernung), M1–M5, N1–N6 → in Korrekturrunde 1 bearbeitet; QA-Runde 2 steht aus.
- **Bekannte Risiken:** „Webseite, nur HTML“, Händler-Anzeigenseite und andere Kategorien nicht mit echten Seiten
  geprüft; Fehlklassifikation durch Anbieter; Rechner wertet unbekannten Anbieter in der Vergleichsbasis wie privat;
  Verbraucher-AGB zum dauerhaften Speichern nicht zitiert (M5).
- **QA-Runde 2 (77b773b): FREIGABE MIT AUFLAGEN** – H1–H3, M1–M3, M5, N3 bestätigt behoben; Kleinanzeigen bitgleich;
  32/32 Mutanten erkannt. Auflage Q2-H1 (Nachfassen nennt Betrag, obwohl der Brief keinen nannte; Desktop/Handy
  speicherten das rechnerische Erstangebot) → in PR #4 behoben (`betrag_im_brief`, 6ef9a49) und hier um „Ausland“
  ergänzt; Q2-M2 (ARCHITECTURE/QUELLEN/Backlog P2-05c/P2-05d), Q2-N1 (`DEU-`/`GER-`/`BRD-` = Inland), Q2-N3
  (`ort_kurz`) erledigt. Q2-M1 war eine Fehldiagnose (Tabelle hat 7 Spalten; zu kurz sind ältere Zeilen). Q2-M3:
  alte Fixtures in 45ae636/2ce4649 → **Squash-Merge Pflicht**. Q2-M4 (Pkw-Campingbusse wie „Van/Kleinbus“ werden
  abgewiesen) → Betreiberfrage.
- **Nächster sinnvoller Schritt:** PR gegen den Integrationszweig nach dem Merge von PR #4.

## Phase 2 (vorgezogen) – Gespeicherte Seiten einlesen, wieder aufgenommen (14.10.2026)

### P2-05 (Teil) – Hinweise statt Sperre, Anrede mit Verkäufername · Status: REVIEW

- **Zusammenführung mit PR #5 (14.10.2026):** Der Merge des Integrationszweigs in diesen Zweig (d31c2dc) ließ in
  `scout.py` beide Fassungen von `main()` stehen (Datenbank-Start ohne Sicherungsordner, `import` fehlte im zweiten
  Aufruf) → 8 CLI-Tests rot. Behoben; außerdem nutzt ein Import-Test statt `:memory:` eine Temp-Datei (der
  Migrationsrahmen öffnet eigene Verbindungen). Danach **464 passed**, ruff grün.
- **Nachfassen ohne Betrag (QA P2-05b, Befund Q2-H1, gilt schon für F14):** Nannte der Erstbrief keinen Betrag, nannte
  das Nachfassen trotzdem „Mein Angebot über … steht weiterhin“, und Desktop/Handy speicherten beim Kontakt das
  rechnerische Erstangebot als `angebot_betrag`. Jetzt eine Regel `betrag_im_brief` für Brief, Nachfassen, Zeile
  (`brief_betrag`), API und Handy; Report beschriftet „rechnerisch, nicht im Anschreiben“. Zwei Tests, beide Mutationen
  erkannt; **465 passed**.
- **F14 umgesetzt (Betreiberentscheidung 14.10.2026, Orchestrator):** Bei unbekannter Fahrzeugart Ampel höchstens
  „gelb“ (`bewerte_anzeige`) und Brief ohne Betrag (`kontext`, `mit_angebot`); Hinweistext nennt beides. Zwei neue
  Tests, beide Änderungen per Mutationsprobe in einer Kopie erkannt. PR #4 während der Änderung als Entwurf markiert.

- **QA-Runde 7 (Stand be0afd2): FREIGABE MIT AUFLAGEN** (für den PR, nicht für den Merge). 374 passed; 18 echte Seiten
  identisch zur Agentenanalyse; nicht bestätigt ohne Hinweis 0; künstliche Cache-id in keiner Ausgabe; Rechner
  unverändert; Mutationen 24 von 28 erkannt.
  - **A1 / H7-1 (HOCH, Betreibervorbehalt = F14):** Wohnwagen ohne Art-Wort werden als „Sonstige“ gerechnet: 10 der
    Top 20 der echten Daten sind Wohnwagen, Briefangebote z. B. 25.300 € statt 15.200 € (als Wohnwagen gerechnet).
    **Kein Merge und keine produktive Nutzung des Seitenimports, bevor der Betreiber F14 entschieden hat.**
  - A2: M7-1 (Schutztest enthielt die Namen ROT13-lesbar → gesalzene SHA-256-Werte, jetzt inkl. docs/) und M7-2
    (README: Mail-Anhang und Handy-Offline-Speicher als Speicherorte) behoben; N7-3 (Beleg ROADMAP) festgeschrieben.
  - Backlog: M7-3 (Laufzeit je Kandidat), N7-1 („KaufeWohnmobile“), N7-2 (Modell aus Bindestrich-Ketten), N7-4
    (Besichtigungsbasis friert vorsichtige Art ohne Hinweis ein), N7-5 (Formulierungen); fehlende Tests:
    Dublettenfilter in `vergleichsbasis`, `rechne --marktwert`, unbekannte Art + manueller Marktwert.

- **Anlass:** Betreiberentscheidung 14.10.2026: „möglichst jedes Wohnmobil anschreiben“, Brief mit weniger
  Modellname und mit dem Profilnamen (ADR-021). Damit ist der BLOCKED-Grund (K-A als Sperr-Risiko) entfallen.
- **Verantwortliche Agenten:** `source-integrations` (Import, Parser, Ausgaben), `acquisition-analyst` (Brief,
  Bewertungs-Vorstufe, eigener Worktree, danach zusammengeführt), `qa-security-reviewer` (Runde 5), Orchestrator
  (`scout.py rechne`, Doku).
- **Zweig/Commits:** `claude/phase2-seitenimport`: 12cef17/a912c83/bcdb68b (Zwischenstände „ungeprüft“), 5174eef
  (Korrektur nach QA-Runde 5), 9479b6b + fc086f3 (Anschreiben, Merge), 7f96a8e (Doku), Korrektur nach QA-Runde 6.
- **Geänderte Dateien (Auswahl):**
  - `wmscout/bewertung/anschreiben.py` (`hinweise`, `verkaeufer_name`, `anrede_name`, `art_bestaetigt`)
  - `wmscout/bewertung/auswertung.py` (`fuer_rechner`, Feld `hinweise`)
  - `vorlagen/anschreiben.txt`, `vorlagen/nachfassen.txt`
  - `wmscout/eingang/seiten.py` (`haupttabelle_ids`, strenger Kopf), `wmscout/importer.py`, `wmscout/datenbank.py`
    (`detail_art`, GLOB)
  - `wmscout/quellen/kleinanzeigen/parser.py` (Profilname), `wmscout/normalisierung/person.py` (neu)
  - `wmscout/ausgabe.py`, `wmscout/benachrichtigung.py` (Hinweise in CSV, Datei, Mail)
  - `wmscout/web/api.py`, `wmscout/web/static/mobil.js`, `vorlagen/report.html` (gelbe Hinweiszeile)
  - `scout.py` (`rechne` nutzt `fuer_rechner`), `README.md`
  - Tests: `tests/test_anschreiben.py` (neu), `tests/test_seitenimport.py`, `tests/test_kleinanzeigen_echt.py`,
    `tests/seiten/kleinanzeigen/suchseite_andere_orte.html` (neu, anonymisiert)
- **Implementierte Funktionen:**
  - Nicht bestätigte Fahrzeugart sperrt nicht mehr; Hinweis „Fahrzeugart nicht bestätigt/unbekannt (gerechnet …) –
    bitte prüfen“ in allen Ausgaben.
  - K-A behoben: Der Art-Filter bestätigt nur Treffer aus `#srchrslt-adtable`. Detailseite hat Vorrang (M-W).
  - Brief: „Hallo <Name>,“ aus dem Profil (Hr → Herr, Kleinschreibung korrigiert), Modell nur einmal in der
    Einleitung, danach Marke bzw. „Ihr Wohnmobil“; bei nicht bestätigter Art keine Art im Text.
  - Bei unbekannter Art rechnet die Vorstufe vorsichtig: niedrigster Max-EK über „ohne Art“ und die Art-Wörter im
    Text, Spanne über alle Kandidaten, Sicherheit „niedrig“; Rechner unverändert. `scout.py rechne` nutzt dieselbe
    Logik (`vergleichsbasis`, `bewerte_anzeige`).
  - Brief markenneutral „Ihr <Art> von <Marke>“ (statt „Ihr Hobby …“).
  - Datenschutz: nur der Profilname, nur beim Seitenimport; Zeichen-Whitelist, keine Ziffern/Adressen/Füllwörter;
    keine Telefonnummern/Profil-IDs. Echte Namen und Orte aus Fixtures, Tests und Vorlagen entfernt; ein Test
    (`test_keine_echten_verkaeufernamen_im_repository`) verhindert ihre Rückkehr.
- **Tests:** `.venv/bin/python -m pytest -q -p no:cacheprovider`, `.venv/bin/python -m ruff check .`,
  `node --check wmscout/web/static/mobil.js`, Mutationsproben der Agenten in Kopien
- **Testergebnis (Orchestrator):** Stand 7f96a8e `326 passed`; nach Korrektur Runde 6 (bcdb68b) **`374 passed`**,
  ruff „All checks passed!“. Mutationsproben der Agenten in Kopien: alle erkannt (Runde 6: 17 von 17).
- **Review-Ergebnis:** QA-Runde 5 (Stand a912c83): ABLEHNUNG ohne KRITISCH; K-A, H-T, M-W, N-1..N-3 bestätigt
  behoben. Offen waren H1 (echte Profilnamen in Tests), H2 (Name gespeichert, aber ungenutzt), H3 (unbekannte Art mit
  Titel-Art gerechnet), M1–M4, N1–N5 → bearbeitet. QA-Runde 6 (Stand 7f96a8e): ABLEHNUNG ohne KRITISCH – H1-R (die
  echten Namen kamen über den parallelen Anschreiben-Worktree zurück: der Orchestrator hatte sie dem Agenten als
  Beispiel genannt), H6-1 (unbekannte Art als „Sonstige“: echter Wohnwagen mit Max-EK 54.600 € statt 18.900 € auf
  Rang 3), M6-1..M6-3, N6-1..N6-5 → in Korrekturrunde 2 bearbeitet. QA-Runde 7: steht aus.
- **Bekannte Risiken:**
  - Die echten Profilnamen aus a912c83 stehen in der Historie des Arbeitszweigs (Bereinigung nur mit Freigabe des
    Betreibers; Squash-Merge hält sie aus dem Integrationszweig).
  - F14: Wohnwagen ohne Art-Wort im Text werden wie Wohnmobile gerechnet (zu hoher Max-EK, teils „grün“).
  - Max-EK 0 ergibt Ampel „grau“ (bestehendes Rechnerverhalten).
  - N4: früher falsch bestätigte Inserate werden nicht automatisch herabgestuft.
  - Kein Browser-Klicktest der Hinweiszeile; Windows nicht geprüft.
- **Nächster sinnvoller Schritt:** QA-Runde 7 (letzte erlaubte Runde nach Wiederaufnahme), dann PR gegen den
  Integrationszweig; Betreiberentscheidung F14.

## Phase 2 (vorgezogen) – Gespeicherte Seiten einlesen (13.10.2026)

### P2-05 (Teil) – Gespeicherte Kleinanzeigen-Seiten einlesen · Status: BLOCKED (aufgehoben 14.10.2026, siehe oben)

- **Phase:** 2, vorgezogen. Der Betreiber hat das Paket am 13.10.2026 freigegeben, nachdem der Kleinanzeigen-Webabruf
  0 Treffer lieferte (neues Seitenlayout).
- **Verantwortlicher Agent:**
  - `source-integrations`: Umsetzung; die erste Fassung lief als eingebauter Agent nach Definition, danach als
    Projekt-Agent.
  - `qa-security-reviewer`: vier Prüfungen.
- **Zweig/Commits:** `claude/phase2-seitenimport`: 796eda6 (Umsetzung), 8c212c2 (Runde 1), 981398e (echte Seiten),
  fd9c580 (Runde 2), 9b2396d (Runde 3). Die Zwischenstände 6df53c1/a83fe4f sind als „ungeprüft“ markiert.
  Kein PR, weil BLOCKED.
- **Geänderte Dateien:**
  - `wmscout/eingang/` (neu)
  - `wmscout/importer.py`
  - `wmscout/datenbank.py` (`ohne_details`-Filter, Import-Suchwerte; keine Schemaänderung)
  - `wmscout/quellen/kleinanzeigen/parser.py` (neues Layout, Detailliste, Anzeigen-ID)
  - `wmscout/quellen/kleinanzeigen/adapter.py`
  - `wmscout/normalisierung/fahrzeug.py` (Basismarken-Normalisierung, `arten_im_text`)
  - `wmscout/bewertung/anschreiben.py` (Sperrgrund Fahrzeugart)
  - `wmscout/web/api.py` (`POST /api/import`)
  - `vorlagen/report.html` (Knopf, Meldungen)
  - `scout.py` (`import`)
  - `config.yaml` (`import.ordner`)
  - `.gitignore`, `README.md`
  - Tests: `tests/test_seitenimport.py`, `tests/test_kleinanzeigen_echt.py`, `tests/seiten/kleinanzeigen/*.html`
    (anonymisiert, IDs/Orte verfremdet)
- **Implementierte Funktionen:**
  - Im Browser gespeicherte Such- und Detailseiten aus `import/` einlesen. Das geht per Knopf, per
    `scout.py import` und über die API.
  - Kein Netzabruf, auch später kein automatisches Nachladen von Detailseiten (ADR-010).
  - Dateien wandern nach `eingelesen/<Datum>/` bzw. `nicht_erkannt/`.
  - Grenzen: 25 Dateien bzw. 20 s je Klick, 20 MB je Datei.
  - Fahrzeugart nur aus Art-Filter oder Detailseite gilt als bestätigt und ist anschreibbar. Titel und Suchbegriff
    gelten als vorläufig und werden gesperrt (ADR-020).
- **Tests:**
  - `.venv/bin/python -m pytest -q`
  - `.venv/bin/python -m ruff check .`
  - Klicktest (Chromium headless)
  - Lauf mit den 18 echten, vom Betreiber gespeicherten Seiten (Temp-DB, Netz gesperrt)
  - Mutationsproben (QA)
- **Testergebnis:**
  - `194 passed`, ruff „All checks passed!“.
  - Klicktest: Knopf, Meldung und Neuladen funktionieren, keine JS-Fehler (Stand 796eda6).
  - 18 echte Seiten: 16 Such- und 2 Detailseiten, 0 nicht erkannt, 352 neu, 42 bekannt.
  - Arten: bestätigt 2, vorläufig 186, unbekannt 164; bereit 0; „nicht bestätigt und bereit“ 0.
  - Reihenfolge vorwärts/rückwärts: 0 Abweichungen.
  - Windows: nicht geprüft (CI läuft beim Push; noch nicht ausgewertet).
- **Review-Ergebnis:** Vier QA-Prüfungen, alle ABLEHNUNG. Die Befunde der jeweils vorigen Runde waren jedes Mal behoben.
  1. K1 (Fahrzeugart ging verloren), H1, M1–M4 → behoben in Runde 1.
  2. K1-R (Stichwort der Suchseite galt als Fahrzeugart), K1-D, M6, M7 → behoben in Runde 2.
  3. K-T (Titel mit mehreren Arten) und R-O (Reihenfolge) → behoben in Runde 3 mit der Regel „nur bestätigte Art“.
  4. **K-A (KRITISCH, offen):** Der Art-Filter einer Suchseite würde auch die Anzeigen im Block „Weitere Ergebnisse
     in anderen Orten“ (`#srchrslt-adtable-altads`) bestätigen. Diese Anzeigen ignorieren Filter und Kategorie.
     Belegt mit einem echten Original und eingesetztem Filter: „Citroen Campster“ wäre als Teilintegrierter
     anschreibbar, mit einem Max-EK von 37.300 € statt 31.100 €.
  - Weitere offene Befunde: H-T (fehlender Test für die Garantie „Detailseite ohne Art bestätigt nicht“), M-W (zwei
    bestätigte Quellen widersprechen sich), N-1 bis N-3.
- **Bekannte Risiken:**
  - Nicht belegt ist, ob echte, mit Art-Filter gespeicherte Seiten `art_s:` in canonical/og:url tragen. Unter den
    18 Originalen ist keine Filterseite. Fehlt `art_s:`, ist nur über Detailseiten etwas anschreibbar.
  - Der Betreiber nutzt die Vorabversion bereits. Ältere Zweigstände konnten falsche Arten erzeugen; erneutes Einlesen
    mit dem aktuellen Stand sperrt sie (M-A).
- **Grund für BLOCKED:** Laut Skill `scout-cycle` sind höchstens 3 Korrekturrunden je Paket erlaubt; nach der dritten
  ist ein KRITISCH-Befund offen.
- **Nötige Entscheidung des Betreibers:**
  - (a) Eine 4. Runde ausnahmsweise erlauben, nur für K-A, H-T und M-W. Vorschlag: Der Filter bestätigt nur Anzeigen
    aus der Haupttabelle `#srchrslt-adtable`, und eine echte Filterseite wird geliefert.
  - (b) Übergangsweise nur Detailseiten als Bestätigung zulassen. Dann ist K-A ausgeschlossen, braucht aber ebenfalls
    eine kleine Runde.
  - (c) Den Stand ohne PR liegen lassen.
- **Nächster sinnvoller Schritt:** Entscheidung des Betreibers sowie eine mit Art-Filter gespeicherte Ergebnisseite als
  Testdatum.
## Phase 1 (vorgezogen) – Datensicherung und Migrationsrahmen (14.10.2026)

### P1-02 / P1-03 – Sicherung, Wiederherstellung, Migrationsrahmen · Status: DONE (PR #5 gemergt 14.10.2026)

- **Phase:** 1, vorgezogen als Voraussetzung für die Team-Übersicht (Tabelle `bearbeitung`, Schema-Version 3) und
  für jede weitere Schemaänderung (Regel 3).
- **Verantwortliche Agenten:** `scout-data-engineer` (Umsetzung, zwei Korrekturrunden), `qa-security-reviewer`
  (zwei Prüfungen), Orchestrator (Doku-Belege, Commits).
- **Zweig/Commits:** `claude/phase1-sicherung-migration` (Worktree): 1b104ad (Umsetzung), e8b1be1 (Runde 1),
  Korrekturrunde 2 (dieser Commit).
- **Geänderte Dateien:**
  - `wmscout/sicherung.py` (neu): `sichere`, `wiederherstellen` (mit `--bestaetigt`, `--ohne-fotos`), Aufbewahrung
  - `wmscout/migrationen.py` (neu): `schema_version`, Schritte 2 und 3, `migriere`, `pruefe_wiederherstellbar`
  - `wmscout/datenbank.py` (ruft `migriere` auf), `wmscout/team.py` (kein eigenes Schema mehr), `wmscout/app.py`
  - `scout.py` (`sichern`, `wiederherstellen`), `config.yaml` (Abschnitt `sicherung`), `README.md`
  - Tests: `tests/test_sicherung.py`, `tests/test_migration.py`
- **Implementierte Funktionen:**
  - Sicherung über die SQLite-Backup-API mit `integrity_check`, Fotos als ZIP; Aufbewahrung `behalten` aus der
    Konfiguration; eigene und gerade verwendete Sicherungen sind vor dem Aufräumen geschützt (auch bei Uhrsprung).
  - Wiederherstellung nur mit Bestätigung: Quelle nur lesend in eine Arbeitskopie, Prüfung (Integrität, Scout-DB,
    Version), Sperrprüfung vor und kurz vor dem Austausch, Vorher-Sicherung, atomarer Austausch, Fotos mit Rückweg.
  - Migrationen: Sicherung vorher (ohne Aufräumen), je Schritt eine Transaktion, idempotent, parallel startende
    Prozesse sicher (Reservierung der Sicherungsnummer, Neuprüfung), „DB neuer als Code“ bricht verständlich ab.
  - Windows-taugliche Datei-URIs (Laufwerk, UNC), CLI-Meldungen ohne Traceback, Typprüfung der Konfiguration.
- **Tests:** `pytest -q -p no:cacheprovider`, `ruff check .` (Python der Haupt-`.venv`), Mutationsläufe der Agenten
  und der QA in Kopien, QA-Reproduktionsskripte (Uhrsprung, Parallelprozesse, defektes ZIP, Sonderzeichen-Pfade)
- **Testergebnis (Orchestrator):** nach Korrekturrunde 2 `182 passed`; nach Ergänzung N-1 `182 passed`, ruff „All checks passed!“.
  Agent: 55 Mutanten, nach Nachträgen alle getötet (Volllauf nach den letzten Tests nicht wiederholt).
- **Review-Ergebnis:**
  1. QA-Runde 1 (1b104ad): ABLEHNUNG – K1 (älteste Sicherung zurückspielen → leere DB), H1, M1–M5, N1–N4.
  2. QA-Runde 2 (e8b1be1): FREIGABE MIT AUFLAGEN – alle Runde-1-Befunde behoben; neu Q-F1–Q-F10 (MITTEL/NIEDRIG).
  3. Korrekturrunde 2: Q-F1–Q-F10 und fehlende Mutantentests bearbeitet.
  4. QA-Runde 3 (001fe60): **FREIGABE** – alle Q-F behoben (eigene Nachstellung), 64 von 69 Mutanten getötet (alle 55
     des Agenten); 8 Prozesse gleichzeitig: 8 eindeutige, intakte Sicherungen. Offen: N-1 (MITTEL, Schutztest „Aufräumen
     löscht nie die DB“) → vom Orchestrator ergänzt, Mutant X1 jetzt erkannt; N-2..N-7 (NIEDRIG) → Backlog.
- **Bekannte Risiken:** Windows und Netzlaufwerke nicht real geprüft; Sperrprüfung erkennt nur aktive
  Schreibvorgänge (App vorher beenden; echte Laufsperre mit P1-04); Sicherungen enthalten personenbezogene Daten
  (Löschfristen mit P1-14a).
- **CI Windows (PR #5):** 7 Tests rot – offene SQLite-Verbindungen in Tests sperrten unter Windows die Datei, ein
  Testordner enthielt `?`. Behoben (Tests schließen Verbindungen; `_ersetze` wiederholt `os.replace` bei kurzzeitiger
  Sperre durch Virenscanner/Indexdienst, danach Meldung „in Benutzung“; zwei neue Tests). Lokal 184 passed.
- **Backlog aus QA-Runde 3:** N-2 verwaiste `-journal`-Begleitdateien von Arbeitskopien; N-3 Meldung bei
  Schreibschutz; N-4 Doppelfehler im Fotoschritt; N-5 Tests für `ordner: ""`, Foto-`.teil` im Fehlerpfad,
  ZIP_DEFLATED-Fehler, CLI-Hinweis `--ohne-fotos`; N-6 `\\?\unc\` in Kleinschreibung.
- **Nächster sinnvoller Schritt:** PR gegen `claude/gifted-heisenberg-d1cjlr`; danach Team-Übersicht (Tabelle
  `bearbeitung`, Schema-Version 3).

## Phase 0 – Bestandsaufnahme (13.10.2026)

Zweig `claude/phase0-agentensystem` (Basis `claude/gifted-heisenberg-d1cjlr`, Commit 3f75f67).
Commits: 185dc0b, 548c1fc, c31d668, aadfd67 und der Korrektur-Commit zu P0-07.

### Hinweis zur Agentennutzung

Claude Code lädt die Projekt-Agenten in `.claude/agents/` erst beim Start einer Sitzung. In der Sitzung, in der sie
angelegt wurden, ließen sie sich noch nicht aufrufen. Die Fehlermeldung lautete: „Agent type 'scout-architect' not found“.

Deshalb liefen zwei Aufträge über eingebaute Agenten, jeweils mit der Anweisung, die Agentendefinition zu lesen und
exakt danach zu handeln:
- die Architektur-Bestandsaufnahme (P0-03) über den eingebauten Nur-Lese-Agenten `Plan`,
- die Quellenrecherche (P0-04) über einen eingebauten Agenten mit Web-Recherche.

Nach einem Neustart der Sitzung waren die Projekt-Agenten geladen. Ab P0-05 liefen alle Aufträge über die echten
Projekt-Agenten.

### P0-07 – Unabhängige Prüfung der Planung · Status: DONE

- **Phase:** 0
- **Verantwortlicher Agent:** `scout-architect` und `qa-security-reviewer` (Projekt-Agenten, parallel und unabhängig);
  Korrekturen durch den Orchestrator
- **Geänderte Dateien (Korrekturrunde 1 von höchstens 3):**
  - `docs/ARCHITECTURE.md`, `DECISIONS.md`, `ROADMAP.md`, `TEST-REPORT.md`, `WORKLOG.md`
  - `.claude/skills/scout-cycle/SKILL.md`, `.claude/loop.md`, `.claude/agents/*.md`
  - `tests/test_projekt.py`
- **Implementierte Änderungen:**
  - **Belege:** Falsche Datei:Zeile-Belege korrigiert:
    - R1: `importer.py:39-40`
    - R7: `app.py:59,102`, `scout.py:198`, `api.py:54`
    - R8: `importer.py:108-125`
    - R18: `pyproject.toml:6`
  - **Neue Risiken:**
    - R19: Detailabruf ohne Freigabeprüfung
    - R20: keine Push-Schnittstelle; Plattform und Eingangskanal sind vermischt
  - **Kleinanzeigen-Abschaltung:** P1-01 geteilt.
    - P1-01a schaltet ohne Abhängigkeit ab. Das ist nötig, weil Regel 12 die Abschaltung bereits verlangt.
    - P1-01b, die lokale Ausnahme, ist BLOCKED, bis der Betreiber Regel 12 selbst ändert.
    - F2 entfällt, weil ein ehrlicher User-Agent nach Regel 11 Pflicht ist.
  - **Phase 1:**
    - Abnahmekriterien vervollständigt.
    - Agenten neu zugeordnet:
      - P1-05 → `scout-data-engineer`
      - P1-11a → `source-integrations`
      - P1-11b → `scout-data-engineer`
      - P1-14 aufgeteilt in 14a (Daten/Logs) und 14b (Service Worker)
    - P1-06 ohne Schemawechsel und ohne Abhängigkeit von F7.
    - Plan für den ersten Durchgang mit exklusiven Dateien je Agent.
  - **Schemaversionen:** einheitliche Zählung 1–6 mit Schutzregeln. Die Laufsperre kommt als minimale Tabelle
    `suchlaeufe` in Version 3.
  - **Neue ADRs:**
    - ADR-016: Plattform ≠ Eingangskanal
    - ADR-017: Push-Eingang
    - ADR-018: QA mit `Bash`
    - Neues Paket P2-00
  - **Skill:** eigene Worktrees für parallele Pakete; eine Abhängigkeit gilt erst nach dem Merge als erfüllt; nur der
    Orchestrator pflegt die Planungsdokumente und committet; `loop.md` läuft nicht parallel zum Skill.
  - **Agenten:** Implementierungsagenten haben einen Abschnitt „Git“ bekommen (kein Commit, kein Push). Der Architekt
    erhält Diffs als Text.
  - **Testbericht:** Befundzahlen korrigiert (8 MITTEL, 7 NIEDRIG). R1 und R3 als KRITISCH geführt. Q1 nach der
    QA-Skala auf KRITISCH angehoben.
  - **`tests/test_projekt.py` erweitert:**
    - genaue Werkzeugmenge je Prüfagent und genaues Modell je Agent
    - kein zusätzlicher Frontmatter-Schlüssel (z. B. `permissionMode`)
    - Skill-Grenzen und die 10 Punkte von `loop.md`
    - neuer Test: Jeder `datei:zeile`-Beleg in ARCHITECTURE, TEST-REPORT, ROADMAP und DECISIONS zeigt auf eine
      existierende Zeile
- **Tests:**
  - `.venv/bin/python -m pytest -q`
  - `.venv/bin/python -m ruff check .`
  - Mutationsprobe von `test_projekt.py` in einem separaten Worktree
- **Testergebnis:**
  - Mutationsprobe: Jede Mutation wird erkannt (jeweils „1 failed“):
    - alte ARCHITECTURE mit falschen Belegen
    - Architekt mit `Bash`
    - Architekt auf `haiku`
    - Skill-Grenze „5“ entfernt
    - `permissionMode` ergänzt
    - Punkt 9 aus `loop.md` entfernt
  - Gesamtsuite nach der Korrektur: `96 passed`; ruff „All checks passed!“
- **Review-Ergebnis:**
  - Architekt: **FREIGABE MIT AUFLAGEN**
    - vor Phase 1: A1, A2, A3, A12, alle umgesetzt
    - vor Phase 2: A4, umgesetzt als ADR-016/017 und Paket P2-00
    - A5–A14 übernommen
  - QA: **FREIGABE MIT AUFLAGEN**
    - kein KRITISCH-Befund im Diff
    - HOCH: B1 (Belege) und B2 (WORKLOG-Felder), beide behoben
    - MITTEL: B3, M1, M2, behoben bzw. als ADR-018 dokumentiert
    - NIEDRIG: N1–N3, behoben
  - Bestätigt von der QA: Testzahlen (81 → 91), Coverage-Werte und CI grün für aadfd67 (alle vier Jobs).
- **Bekannte Risiken:**
  - Die QA kann über `Bash` technisch schreiben. Eine technische Sperre über `.claude/settings.json` ist eine
    Berechtigungsänderung; die entscheidet der Betreiber (F13). Bis dahin vergleicht der Orchestrator vor und nach jedem
    QA-Lauf `git rev-parse HEAD`, `git status --short --ignored` und `git stash list`.
  - Die Zitate in `SOURCES.md` sind nicht am Original geprüft (P2-01).
- **Korrekturrunde 2:** Nachprüfung der QA nach Runde 1
  - Urteil: **FREIGABE MIT AUFLAGEN**. B1–B3, M1, M2, N1 und N3 sind behoben; 14 von 14 Mutationen werden erkannt;
    `96 passed`.
  - Neue Befunde: K1–K5. Kein KRITISCH- oder HOCH-Befund.
  - Behoben in Runde 2:
    - **K1:** P1-02 verlangt jetzt eine ausdrückliche Bestätigung vor der Wiederherstellung. Die technische Sperre
      während eines Laufs kommt mit P1-04.
    - **K2:** ADR-018 und Skill vergleichen jetzt `rev-parse HEAD`, `status --ignored` und `stash list`.
    - **K4:** Die Grenze der Belegprüfung steht im Test; `WORKLOG.md` wird mitgeprüft.
    - **K5:** Die Dateilisten für P1-01a und P1-12 sind ergänzt.
    - **K3:** PR-Nummer siehe unten.
  - Tests nach Runde 2: `97 passed`, ruff grün.
  - Runde 2 betraf nur MITTEL- und NIEDRIG-Befunde in der Doku. Die QA hat sie **nicht erneut geprüft**.
- **Commit/PR:** 7a99f82 (Runde 1), a8a7b89 (Runde 2); PR https://github.com/Vroind-ausm-All/Wohnmobil-Crawler/pull/3 (gegen den Integrationszweig, nicht gemergt)
- **Nächster sinnvoller Schritt:** PR gegen den Integrationszweig; Freigabe von Phase 1 und Antworten auf F1, F12
  einholen

### P0-06 – Roadmap, Backlog, Kennzahlen · Status: DONE

- **Phase:** 0
- **Verantwortlicher Agent:** Orchestrator
- **Geänderte Dateien:** `docs/ROADMAP.md`, `README.md` (Verweise)
- **Implementierte Funktionen:**
  - Phasen 0–6 mit Abnahmekriterien
  - Backlog mit IDs, Prioritäten, Agenten, Abhängigkeiten und Akzeptanzkriterien (Phase 1 vollständig; Phasen 2–6 werden
    vor ihrer Freigabe ergänzt)
  - 13 Kennzahlen mit Definition und Datengrundlage
  - offene Betreiberfragen F1–F13
  - Zuordnung der früheren Phasenzählung
- **Tests:** `test_projekt.py`, Belegprüfung
- **Testergebnis:** siehe P0-07
- **Review-Ergebnis:** geprüft in P0-07 (Architekt und QA)
- **Bekannte Risiken:** Die Pakete der Phasen 2–6 sind noch grob.
- **Commit/PR:** c31d668, Korrekturen in P0-07
- **Nächster sinnvoller Schritt:** erster Phase-1-Durchgang nach Freigabe

### P0-05 – QA-Bestandsaufnahme · Status: DONE

- **Phase:** 0
- **Verantwortlicher Agent:** `qa-security-reviewer` (Projekt-Agent). Der erste Versuch brach am Nutzungslimit der
  Sitzung ohne Ergebnis ab; der zweite lief vollständig.
- **Geänderte Dateien:** `docs/TEST-REPORT.md` (vom Orchestrator aus dem Bericht übernommen), `docs/ROADMAP.md`
  (P1-11 bis P1-15)
- **Implementierte Funktionen:** –
- **Tests:**
  - `pytest -q -p no:cacheprovider`
  - `ruff check .`
  - Coverage außerhalb der `.venv`
  - Missbrauchsskripte im Scratchpad mit temporärer Datenbank
- **Testergebnis:**
  - `91 passed in 17.16s`
  - ruff: „All checks passed!“
  - Abdeckung 88 %; schwach abgedeckt sind `netz.py` (27 %), `app.py` (52 %) und `benachrichtigung.py` (55 %)
- **Review-Ergebnis:** **FREIGABE MIT AUFLAGEN**
  - **KRITISCH:** Q1, angehoben in P0-07; dazu R1 und R3
  - **HOCH:** Q2 und Q3; dazu R5
  - **MITTEL:** acht Befunde (Q4–Q11)
  - **NIEDRIG:** sieben Befunde (Q12–Q18)
  - keine XSS-Lücke, keine Geheimnisse im Repository
- **Bekannte Risiken:** Nicht geprüft wurden:
  - Q6 und Q7 im echten Browser bzw. hinter dem Proxy
  - Performance bei großem Datenbestand
- **Commit/PR:** aadfd67
- **Nächster sinnvoller Schritt:** Befunde in Phase 1 beheben (P1-01a, P1-12, P1-13, P1-14a/b)
- **Hinweis:** Die QA meldete Änderungen im Arbeitsbaum, die nicht von ihr stammten. Es waren die Doku-Dateien, die der
  Orchestrator parallel geschrieben hatte. Die QA selbst hat nur unter `/tmp` geschrieben.

### P0-04 – Quellenrecherche · Status: DONE (mit Einschränkung)

- **Phase:** 0
- **Verantwortlicher Agent:** `source-researcher` (ausgeführt als eingebauter Agent nach Definition, siehe Hinweis oben)
- **Geänderte Dateien:**
  - `docs/SOURCES.md`
  - `docs/DECISIONS.md` (ADR-010)
  - `.claude/agents/source-integrations.md` (kein Serverabruf beim manuellen Import)
- **Implementierte Funktionen:** –
- **Ergebnis:**
  - Kleinanzeigen, mobile.de (AGB-HB), AutoScout24 und Meta untersagen automatisiertes Auslesen.
  - Zulässig und ohne Vertrag testbar sind zwei unabhängige Kanäle: manueller Import und E-Mail-Suchbenachrichtigungen.
  - Einziger belegter offizieller Lesezugang: mobile.de API-Account.
- **Tests:** – (Recherche)
- **Testergebnis:**
  - Direkte Seitenabrufe scheiterten in der Recherche-Umgebung (DNS). Die Zitate stammen deshalb aus
    Suchindex-Auszügen.
  - `robots.txt`: nicht geprüft
- **Review-Ergebnis:** in P0-07 nicht inhaltlich geprüft (keine Abrufe gegen Marktplätze)
- **Bekannte Risiken:** Der Wortlaut der AGB kann von den Auszügen abweichen (P2-01, BLOCKED).
- **Commit/PR:** 548c1fc
- **Nächster sinnvoller Schritt:** AGB-Originale im Browser gegenlesen (Betreiber); Anfrage an mobile.de vorbereiten

### P0-03 – Architektur- und Risikoüberblick · Status: DONE

- **Phase:** 0
- **Verantwortlicher Agent:** `scout-architect` (ausgeführt als `Plan`-Agent nach Definition, siehe Hinweis oben)
- **Geänderte Dateien:**
  - `docs/ARCHITEKTUR.md` → `docs/ARCHITECTURE.md`
  - `docs/DECISIONS.md`
  - `README.md`
- **Implementierte Funktionen:** –
- **Ergebnis:**
  - Modulübersicht, Datenfluss, Ist-Schema
  - Risiken R1–R18; R19 und R20 kamen in P0-07 dazu
  - Ziel-Datenmodell mit 9 Entitäten, Migrationsstrategie, Nebenläufigkeit
- **Tests:** Der Orchestrator hat die Risiken im Code stichprobenartig nachgeprüft:
  - R1: `config.yaml:196`, `importer.py:39-40`
  - R2: `config.yaml:32`
  - R3: `datenbank.py:49-53`
  - R5: `report.html:406`, `mobil.js:483`
  - R14: `api.py:434-437`
- **Testergebnis:**
  - Inhaltlich bestätigt.
  - Mehrere Zeilennummern waren falsch. Gefunden in P0-07, korrigiert und jetzt durch einen Test abgesichert.
  - Die erste Fassung von ADR-005 behauptete, der Kleinanzeigen-Abruf laufe nur auf Start durch den Betreiber. Das ist
    falsch (Auto-Suche) und wurde korrigiert.
- **Review-Ergebnis:** Urteil zum Phasenplan: **FREIGABE MIT AUFLAGEN**. Die Auflagen (a)–(d) sind übernommen.
- **Bekannte Risiken:** siehe `ARCHITECTURE.md` §5
- **Commit/PR:** c31d668
- **Nächster sinnvoller Schritt:** P0-07

### P0-02 – Agentensystem, Regeln, Skill, Loop · Status: DONE

- **Phase:** 0
- **Verantwortlicher Agent:** Orchestrator
- **Geänderte Dateien:**
  - `CLAUDE.md`
  - `.claude/agents/*.md` (8)
  - `.claude/skills/scout-cycle/SKILL.md`
  - `.claude/loop.md`
  - `.gitignore`
  - `tests/test_projekt.py`
- **Implementierte Funktionen:**
  - acht Agenten mit YAML-Frontmatter; Prüfagenten ohne `Edit`/`Write`
  - Modelle: opus für Architektur, Ankaufsbewertung und QA; sonnet für die übrigen
  - SCOUT DEVELOPMENT LOOP mit Schritten A–H und Grenzen
  - Wartungsauftrag für `/loop`
- **Tests:** `.venv/bin/python -m pytest -q`, `.venv/bin/python -m ruff check .`
- **Testergebnis:**
  - Der erste Lauf scheiterte am YAML: Beschreibungen mit „: “ waren ungültig. Behoben durch Anführungszeichen.
  - Danach: `91 passed`, ruff „All checks passed!“
- **Review-Ergebnis:** geprüft in P0-07; Lücken in `test_projekt.py` dort behoben
- **Bekannte Risiken:** siehe ADR-018 (`Bash` bei QA)
- **Commit/PR:** 185dc0b
- **Nächster sinnvoller Schritt:** Projekt-Agenten nach Neustart nutzen (erledigt ab P0-05)

### P0-01 – Repository-Zustand und Entwicklungsbasis · Status: DONE

- **Phase:** 0
- **Verantwortlicher Agent:** Orchestrator
- **Geänderte Dateien:** –
- **Implementierte Funktionen:** –
- **Ergebnis:**
  - `main` enthält nur den Initial-Commit 76cb64d.
  - Integrationszweig: `claude/gifted-heisenberg-d1cjlr`.
  - PR #1 (Grundlage) und PR #2 (Handy-App) sind gemergt. PR #2 war auf den Arbeitszweig von PR #1 gestapelt und kam
    deshalb nicht im Integrationszweig an. Nachgezogen per Merge-Commit 3f75f67.
  - Die Arbeitszweige der PRs sind gemergt. Es gibt keine ungesicherten Änderungen.
- **Tests:** vor dem Push von 3f75f67: `pytest -q`, `ruff check .`
- **Testergebnis:** `81 passed`, ruff grün
- **Review-Ergebnis:** –
- **Bekannte Risiken:** Gestapelte PRs, deshalb ADR-008 (immer gegen den Integrationszweig).
- **Commit/PR:** 3f75f67 (im Integrationszweig)
- **Nächster sinnvoller Schritt:** Arbeitszweig `claude/phase0-agentensystem` anlegen
