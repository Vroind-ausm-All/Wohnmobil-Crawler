# Datenschutzerklärung – Website und Kundenkonto von [PRODUKTNAME]

> **ENTWURF [VERSION] vom [DATUM] – keine Rechtsberatung, vor Veröffentlichung anwaltlich prüfen lassen** (`docs/recht/README.md`).
> Gilt für die Plattform selbst (Website, Registrierung, Kundenkonto, Abrechnung). Die Daten, die Kunden in der Software verarbeiten,
> verarbeitet der Anbieter im Auftrag (AV-Vertrag); dafür ist der jeweilige Kunde verantwortlich.

## 1. Verantwortlicher

[ANBIETER], [ANSCHRIFT], vertreten durch [VERTRETEN DURCH], E-Mail: [E-MAIL].
[Datenschutzbeauftragter: [DATENSCHUTZBEAUFTRAGTER] – falls bestellt, sonst Abschnitt streichen.]

## 2. Aufruf der Website und der Anwendung

Bei jedem Aufruf verarbeitet der Server technisch notwendige Daten: Zeitpunkt, aufgerufene Adresse, Antwortcode, übertragene Datenmenge,
Dauer und die **gekürzte** IP-Adresse. Browser-Kennung und Kopfzeilen werden nicht protokolliert.

* **Zweck:** Bereitstellung, Sicherheit, Fehlersuche. **Rechtsgrundlage:** Art. 6 Abs. 1 lit. f DSGVO (berechtigtes Interesse am sicheren
  Betrieb).
* **Speicherdauer:** Protokolle des Webservers 14 Tage, Systemprotokolle der Anwendung [FRIST]. Vollständige IP-Adressen nur im
  Arbeitsspeicher zur Begrenzung von Massenanfragen und Anmeldeversuchen, höchstens 1 Stunde.
* **Cookies:** nur ein technisch notwendiges Anmelde-Cookie (`HttpOnly`, `SameSite=Lax`, verschlüsselte Übertragung), gültig höchstens
  30 Tage bzw. bis zur Abmeldung. Keine Analyse-, Werbe- oder Drittanbieter-Cookies, kein Tracking, keine eingebundenen Schriften oder
  Skripte von Drittanbietern. [Bei späterer Einbindung anpassen.]

## 3. Registrierung und Kundenkonto

Daten: Firmenname, Name des Ansprechpartners, E-Mail-Adresse, Passwort (nur als Hash gespeichert), gewählte Kennung (Subdomain),
Zeitpunkt und Version der Zustimmung zu AGB und AV-Vertrag, Status des Kontos (z. B. Test, aktiv, gesperrt), Tarif, Nutzungszahlen
(Anzahl Nutzer, Standorte, Anfragen, Speicherbedarf – keine Inhalte).

* **Zweck:** Vertragsschluss und -durchführung, Freischaltung durch den Anbieter, Nachweis der Zustimmung.
  **Rechtsgrundlage:** Art. 6 Abs. 1 lit. b DSGVO; Nachweis der Zustimmung: lit. c und f.
* **Bestätigungs- und Kontomails** (Bestätigung der Adresse, Passwort zurücksetzen, Einladungen, Hinweise zum Konto) werden über
  [SMTP-DIENST] versandt.
* **Speicherdauer:** für die Vertragsdauer; nach Vertragsende werden die Kontodaten nach [FRIST] gelöscht, soweit keine
  Aufbewahrungspflicht besteht (Abrechnungsdaten bis zu 10 Jahre, § 147 AO, § 257 HGB).
* Registrierungen ohne bestätigte E-Mail-Adresse werden nach 24 Stunden gelöscht.

## 4. Bezahlung

Die Zahlung erfolgt über Stripe [Vertragspartner und Anschrift ergänzen] mit SEPA-Lastschrift, PayPal oder Überweisung. Firma, Anschrift und
E-Mail-Adresse für die Rechnung übermittelt der Anbieter an Stripe. Zahlungsdaten gibt
der Kunde **nur auf der Seite des Zahlungsanbieters** ein; der Anbieter erhält davon nur den Zahlungsstatus (z. B. bezahlt, fehlgeschlagen),
eine Kunden- und Rechnungsreferenz und den Betrag. Der Zahlungsanbieter und ggf. PayPal verarbeiten die Daten in eigener
Verantwortung nach ihren Datenschutzhinweisen [Links einfügen]; dabei kann eine Bonitäts- oder Identitätsprüfung durch diese Anbieter
stattfinden.

* **Rechtsgrundlage:** Art. 6 Abs. 1 lit. b DSGVO; Aufbewahrung der Rechnungen: lit. c (§ 147 AO, § 257 HGB).

## 5. Weitergeleitete Suchbenachrichtigungen

Jeder Kunde erhält eine persönliche Eingangsadresse eines gemeinsamen Postfachs (`eingang+…@[DOMAIN]`). Mails an diese Adresse werden
abgeholt, nur bei bekannten Absendern (Fahrzeugbörsen) eingelesen und der Datenbank des Kunden zugeordnet; die Verarbeitung der Inhalte
erfolgt im Auftrag des Kunden (AV-Vertrag). Nicht zuordenbare Mails werden ohne Inhalt im Protokoll vermerkt und nach [FRIST] gelöscht.

## 6. Empfänger

Hoster [HOSTER] und Mail-Anbieter [MAIL-ANBIETER] als Auftragsverarbeiter, [SMTP-DIENST] für den Versand, Stripe für die
Bezahlung, Steuerberatung im Rahmen der Buchhaltung. Keine Weitergabe zu Werbezwecken. [Drittlandübermittlung: je Anbieter prüfen und
hier angeben, z. B. Angemessenheitsbeschluss oder Standardvertragsklauseln.]

## 7. Ihre Rechte

Auskunft (Art. 15), Berichtigung (Art. 16), Löschung (Art. 17), Einschränkung (Art. 18), Datenübertragbarkeit (Art. 20) und Widerspruch
gegen Verarbeitungen auf Grundlage berechtigter Interessen (Art. 21 DSGVO). Anfragen an [E-MAIL]. Sie können sich bei einer
Datenschutz-Aufsichtsbehörde beschweren, z. B. [ZUSTÄNDIGE LANDESBEHÖRDE am Sitz des Anbieters].

Für Daten, die ein Kunde in der Software verarbeitet (z. B. als Verkäufer eines Fahrzeugs), wenden Sie sich bitte an diesen Kunden; der
Anbieter leitet Anfragen weiter.

## 8. Sicherheit

Übertragung nur verschlüsselt (HTTPS), Passwörter nur als Hash, getrennte Datenbank je Kunde, tägliche Sicherungen, Zugriffsprotokoll.
Einzelheiten: Anlage 2 des AV-Vertrags.

## 9. Keine automatisierte Entscheidung

Es findet keine automatisierte Entscheidungsfindung einschließlich Profiling nach Art. 22 DSGVO statt. [Freischaltung neuer Kunden
erfolgt durch einen Menschen (F20).]

Stand: [DATUM]
