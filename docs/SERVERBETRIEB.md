# Serverbetrieb – Anleitung für den Betrieb auf einem gemieteten Server (P7-04)

Der Scout läuft bisher auf einem Rechner im Büro (`docs/HANDY-APP.md`). Diese Anleitung beschreibt den Umzug auf einen eigenen
Linux-Server, damit das **öffentliche Ankaufsportal** (P7-03, ADR-068) rund um die Uhr erreichbar ist. Sie ist vorbereitet und
**nicht ausgeführt**: Server mieten, Domain, Verträge und die Freischaltung entscheidet der Betreiber (CLAUDE.md, Regel 13).
Ergänzend gilt die Checkliste `docs/PILOTBETRIEB.md`. Technische Anleitung, keine Rechtsberatung.

> **Wichtig:** Programmbefehle immer als Dienstbenutzer ausführen: `sudo -u scout .venv/bin/python scout.py …` (im Ordner
> `/opt/wohnmobil-scout`) – **nie als root**. Sonst legt `scout.py` Datenbank-, WAL- und Sperrdateien als root an, und die Dienste
> scheitern danach mit „readonly database“ bzw. fehlenden Rechten. Unten steht kurz `S=` für `sudo -u scout .venv/bin/python scout.py`.

## 0. Aufbau

```
Verkäufer (Internet) ──HTTPS──► Caddy :443 ──► Ankaufsportal 127.0.0.1:8770  (scout.py portal: nur Formular, Status, Impressum, Datenschutz)
Team (Handy/PC) ──Tailscale──► tailscale serve ──► Team-App 127.0.0.1:8765  (scout.py app: Anmeldung, alles andere)
                                                        │
                       beide Dienste ──► gleiche SQLite-Datenbank /opt/wohnmobil-scout/daten/anzeigen.sqlite (WAL)
```

Vorlagen im Ordner `betrieb/`:

| Datei | Zweck |
|---|---|
| `systemd/wohnmobil-scout-app.service` | Team-App als Dienst (Neustart bei Fehler, gehärtet) |
| `systemd/wohnmobil-scout-portal.service` | Ankaufsportal als Dienst |
| `systemd/wohnmobil-scout-sicherung.service` + `.timer` | tägliche Sicherung um 03:20 |
| `systemd/wohnmobil-scout-datenschutz.service` + `.timer` | wöchentlich Aufbewahrungsfristen anwenden (vorbereitet, aus) |
| `systemd/wohnmobil-scout-plattform.service` | öffentliche Registrierung neuer Kunden (nur SaaS, Abschnitt 14) |
| `logrotate-caddy-portal` | Portal-Protokoll täglich rotieren, nach 14 Tagen löschen |
| `Caddyfile` | HTTPS mit automatischen Zertifikaten, HSTS, Größengrenze, gekürzte IP-Adressen im Protokoll |
| `umgebung.beispiel` | Namen der Geheimnisse (Werte nur auf dem Server, Rechte 600) |
| `config.local.beispiel.yaml` | Server-Einstellungen (Adressen, Proxy, Portal, Impressum) |

## 1. Was nur der Betreiber erledigen kann

- [ ] **Server mieten** (kostenpflichtig): Standort Deutschland/EU, z. B. kleiner virtueller Server mit 2 vCPU, 4 GB RAM, 40 GB SSD.
      Vertrag zur **Auftragsverarbeitung** (AV-Vertrag) mit dem Hoster abschließen.
- [ ] **Domain/Subdomain** für das Portal (z. B. `verkaufen.firma.de`) mit DNS-Eintrag (A/AAAA) auf den Server.
- [ ] **Rechtliche Prüfung** von Impressum, Datenschutzhinweisen und Einwilligungstext (Vorlagen in `vorlagen/portal_*.html`,
      Angaben in `config.local.yaml → portal → impressum`). Danach `texte_geprueft: true` und `verkaeuferportal → einwilligung_version` erhöhen.
- [ ] **Tailscale-Konto** für das Team (Variante A, empfohlen) oder Entscheidung für Variante B (Team-App über Caddy).
- [ ] **Freischaltung** des Portals: `portal → aktiv: true`.
- [ ] Ziel für **Sicherungen außer Haus** (z. B. Speicherplatz bei einem zweiten Anbieter) und dessen Zugang.

## 2. Server vorbereiten (einmalig)

Empfohlen: **Debian 13 („trixie“)** – bringt Python 3.13 mit (das Projekt läuft nur mit 3.13, CLAUDE.md Regel 4).

```bash
apt update && apt full-upgrade -y
apt install -y sudo curl python3.13 python3.13-venv git unattended-upgrades ufw logrotate
dpkg-reconfigure -plow unattended-upgrades          # Sicherheitsupdates automatisch
adduser --system --group --home /opt/wohnmobil-scout scout
ufw allow OpenSSH && ufw allow 80/tcp && ufw allow 443/tcp && ufw enable    # 8765/8770 bleiben zu
```

SSH nur mit Schlüssel (`PasswordAuthentication no` in `/etc/ssh/sshd_config`). Datenträgerverschlüsselung beim Hoster prüfen.

## 3. Programm installieren

```bash
sudo -u scout git clone <Repository-Adresse> /opt/wohnmobil-scout
cd /opt/wohnmobil-scout
sudo -u scout ./installieren.sh                      # legt .venv an, installiert aus gesperrten Hashes
sudo -u scout mkdir -p daten ausgabe import          # müssen vor dem Dienststart existieren (beschreibbare Ordner)
sudo -u scout cp betrieb/config.local.beispiel.yaml config.local.yaml    # dann anpassen
```

**Daten vom Büro-PC übernehmen:** dort `python scout.py sichern`, die Sicherung (`daten/sicherungen/*.sqlite` und `*.fotos.zip`)
nach `/opt/wohnmobil-scout/daten/sicherungen/` kopieren (`sudo -u scout mkdir -p daten/sicherungen`, danach
`chown scout:scout daten/sicherungen/*`) und `sudo -u scout .venv/bin/python scout.py wiederherstellen <Datei> --bestaetigt` ausführen –
**bevor** die Dienste starten. Danach den Scout auf dem Büro-PC nicht mehr parallel benutzen (zwei getrennte Datenbanken).

Ohne übernommene Daten: ersten Inhaber anlegen (`sudo -u scout .venv/bin/python scout.py nutzer einladen NAME --rolle inhaber`).
Ohne angelegte Nutzer ist die Team-App von außen gesperrt.

## 4. Geheimnisse

```bash
mkdir -p /etc/wohnmobil-scout
cp /opt/wohnmobil-scout/betrieb/umgebung.beispiel /etc/wohnmobil-scout/umgebung
chown root:root /etc/wohnmobil-scout/umgebung && chmod 600 /etc/wohnmobil-scout/umgebung
python3 -c "import secrets; print(secrets.token_urlsafe(48))"     # Wert für SCOUT_PORTAL_SCHLUESSEL
```

Nur dort eintragen, nie in `config.yaml`/`config.local.yaml` oder ins Repository. Ein neuer Portal-Schlüssel macht alle
Statuslinks der Verkäufer ungültig.

## 5. Dienste

```bash
cp /opt/wohnmobil-scout/betrieb/systemd/* /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now wohnmobil-scout-app wohnmobil-scout-sicherung.timer
systemctl enable --now wohnmobil-scout-portal       # erst nach Freischaltung (portal → aktiv: true); sonst beendet es sich mit Begründung
journalctl -u wohnmobil-scout-portal -n 30          # Startmeldung bzw. Gründe
```

Die Auto-Suche (`app → auto_suche_stunden`) bleibt aus, solange keine freigegebene Quelle sie braucht (Regel 12).

## 6. HTTPS mit Caddy

```bash
apt install -y caddy
cp /opt/wohnmobil-scout/betrieb/Caddyfile /etc/caddy/Caddyfile     # Platzhalter-Domains ersetzen
mkdir -p /var/log/caddy && chown caddy:caddy /var/log/caddy
cp /opt/wohnmobil-scout/betrieb/logrotate-caddy-portal /etc/logrotate.d/caddy-portal     # täglich, nach 14 Tagen gelöscht
caddy validate --config /etc/caddy/Caddyfile && systemctl reload caddy
```

Caddy holt die Zertifikate selbst, sobald der DNS-Eintrag stimmt, und leitet HTTP auf HTTPS um. Das Portal-Protokoll enthält Zeitpunkt,
Methode, aufgerufene Adresse (ohne #-Teil), Antwortcode, Dauer, Größe und die **gekürzte** IP-Adresse – **keine Kopfzeilen** (also auch
keinen Upload-Token, kein Cookie, keinen Browser-Namen). `logrotate` rotiert täglich und löscht nach 14 Tagen. Genau diese Angaben gehören
in `portal → impressum → server_protokolle` (Datenschutzhinweise).
Grenzen gegen Massenanfragen setzt das Portal selbst (je IP und gesamt); der Debian-Caddy hat ohne Zusatzmodul kein Ratenlimit
(nachrüstbar mit `xcaddy` und dem Modul `caddy-ratelimit` oder per `fail2ban` auf das Protokoll – nicht vorbereitet).

## 7. Zugang fürs Team

**Variante A (empfohlen): nur über Tailscale.** Die Team-App ist im Internet gar nicht sichtbar.

```bash
curl -fsSL https://tailscale.com/install.sh | sh && tailscale up
tailscale serve --bg 8765                            # https://<server>.<tailnet>.ts.net → 127.0.0.1:8765
```

Vorher in der Tailscale-Verwaltung **MagicDNS** und **HTTPS Certificates** einschalten (wie in `docs/HANDY-APP.md`). Diese Adresse als
`app → oeffentliche_url` in `config.local.yaml` eintragen (Links in Benachrichtigungen, Hostprüfung).
**Nicht geprüft:** ob `tailscale serve` einen `X-Forwarded-For`-Kopf setzt. Ohne ihn kommen alle Team-Anfragen von 127.0.0.1: Die
Login-Bremse je Gerät (20 Fehlversuche) gilt dann für das ganze Team gemeinsam, und im Audit-Protokoll steht keine Geräteadresse
(der Nutzer schon). `app → vertrauter_proxy: true` nur setzen, wenn ausschließlich `tailscale serve` die App erreicht und der Kopf
nachweislich gesetzt wird (z. B. kurz `sudo -u scout .venv/bin/python scout.py audit --tage 1` nach einem Login prüfen).

**Variante B: über Caddy.** Block `app.example.de` im `Caddyfile` einkommentieren, in `config.local.yaml`
`app → oeffentliche_url: https://app.example.de`, `vertrauter_proxy: true`, `nur_https: true`. Dann gelten zusätzlich alle
Punkte aus `docs/PILOTBETRIEB.md`. Deren Ratenlimit für `/api/login` im Proxy ist mit dem Debian-Caddy ohne Zusatzmodul **nicht**
umsetzbar (siehe Abschnitt 6) – bis dahin gilt nur die Login-Bremse der App; das ist ein Grund mehr für Variante A.

## 8. Sicherung

- Täglich 03:20 Sicherung durch den Timer (Dienstbenutzer `scout`). Die Sicherung wird geprüft und rotiert (`config.yaml → sicherung → behalten`).
- **Außer Haus kopieren** (Betreiber): z. B. `restic` oder `rclone` mit eigenem Zugang, **verschlüsselt**, als zweiter Timer nach
  der Sicherung. Gelöschte Daten bleiben bis zur Rotation in älteren Sicherungen (`docs/DATENRECHTE.md`).
- **Wiederherstellung einmal üben:** `systemctl stop wohnmobil-scout-app wohnmobil-scout-portal`,
  `sudo -u scout .venv/bin/python scout.py wiederherstellen <Datei> --bestaetigt`, Dienste wieder starten.
- **Aufbewahrungsfristen** (`config.yaml → datenschutz`) wendet die App beim Start und nach Suchlauf/Import an. Ein Server ohne
  Auto-Suche startet selten neu – dann werden z. B. Portal-Anfragen nicht fristgerecht anonymisiert. Dafür liegt der Timer
  `wohnmobil-scout-datenschutz.timer` bei (wöchentlich „datenschutz --ausfuehren --bestaetigt“ als Dienstbenutzer, mit Sicherung vorher); er ist
  **nicht** eingeschaltet – nach Freigabe durch den Betreiber: `systemctl enable --now wohnmobil-scout-datenschutz.timer`.

## 9. Überwachung

- `GET /gesund` (nur GET, nicht HEAD) liefert `{"ok": true}` ohne Anmeldung und ohne Daten (prüft die Datenbank): Team-App
  `curl -fsS http://127.0.0.1:8765/gesund`, Portal `curl -fsS https://verkaufen.example.de/gesund`. Für einen externen
  Verfügbarkeitsdienst nur die Portal-Adresse verwenden. Über den Proxy antwortet die Team-App erst, wenn Nutzer angelegt sind.
- Protokolle: `journalctl -u wohnmobil-scout-app -u wohnmobil-scout-portal -u wohnmobil-scout-sicherung`, `/var/log/caddy/`. Die Dienste
  schreiben nur ins Systemprotokoll (`SCOUT_PROTOKOLL_NUR_KONSOLE=1` in den Units, P7-04b); `ausgabe/scout.log` gibt es nur beim Start von Hand.
  Aufbewahrung: journald (z. B. `SystemMaxUse=` und `MaxRetentionSec=` in `/etc/systemd/journald.conf`).
- **Überwachung mit Alarm** (ADR-082): `sudo -u scout .venv/bin/python scout.py ueberwachung` zeigt, ob alle Dienste antworten (mit Mandanten:
  die App jedes Kunden), ob ein Dienst oder Timer-Lauf fehlgeschlagen ist, wie alt die Sicherungen sind, ob der Speicherplatz reicht und ob
  Mails hängen. Alarm per Mail einrichten:
  1. Mailversand aus Abschnitt 12 (`konto_mails`).
  2. In `config.local.yaml` `ueberwachung → email` eintragen, am besten bei einem **anderen** Mailanbieter als `konto_mails`.
  3. Testen (die Zugangsdaten kommen aus `/etc/wohnmobil-scout/umgebung`):
     `systemd-run --pipe --wait -p User=scout -p WorkingDirectory=/opt/wohnmobil-scout -p EnvironmentFile=/etc/wohnmobil-scout/umgebung
     /opt/wohnmobil-scout/.venv/bin/python scout.py ueberwachung --testmail`
  4. Den Dienst selbst einmal starten: `systemctl start wohnmobil-scout-ueberwachung.service`, dann `systemctl status` dazu (Ergebnis „success“).
  5. Nach Freigabe: `systemctl enable --now wohnmobil-scout-ueberwachung.timer` (alle 5 Minuten).

  Gemeldet wird ab dem zweiten Lauf in Folge, danach täglich erinnert, am Ende kommt eine Entwarnung. `/betrieb` zeigt den letzten Stand.
  **Fällt der ganze Server, sein Netz oder der Mailversand aus, kommt keine Mail** – dafür zusätzlich einen externen Dienst auf die
  Portal-Adresse `/gesund` ansetzen (Auswahl und Kosten: Betreiber).
- Wöchentlich: `sudo -u scout .venv/bin/python scout.py audit --tage 7`, `… scout.py datenschutz` (fällige Löschungen, nur Bericht),
  `systemctl list-timers`.

## 10. Updates

```bash
cd /opt/wohnmobil-scout
sudo -u scout .venv/bin/python scout.py sichern       # zuerst sichern
sudo -u scout git pull
sudo -u scout ./installieren.sh
cp betrieb/systemd/* /etc/systemd/system/ && systemctl daemon-reload     # falls sich die Vorlagen geändert haben
systemctl try-restart wohnmobil-scout-app wohnmobil-scout-portal          # startet nur, was schon läuft
```

Eine nötige Datenbank-Migration läuft beim Start automatisch – mit Sicherung vorher, in einer Transaktion (CLAUDE.md, Regel 3).

## 11. Suchagenten-Mails

Benachrichtigungen der Börsen (P2-06) liest der Scout als `.eml` aus `import/email/` (`eingaenge → email → aktiv: true`). Auf dem
Server müssen die Mails dort ankommen – z. B. per eigenem Postfach und einem Abholprogramm (getmail/fetchmail) oder von Hand.
Einrichtung und Zugangsdaten liegen beim Betreiber; Passwörter nur in `/etc/wohnmobil-scout/umgebung`.

**Mehrere Mandanten: gemeinsames Plattform-Postfach (P8a-01, F3).** Ein IMAP-Postfach für alle Kunden; jeder Kunde leitet die
Suchagenten-Mails automatisch an seine persönliche Plus-Adresse weiter.

1. Postfach beim Mail-Anbieter anlegen (z. B. `eingang@scout.example.de`). **Prüfen**, dass Mails an `eingang+irgendwas@…` zugestellt
   werden (nicht geprüft für IONOS).
2. `config.local.yaml → postfach`: `aktiv: true`, `server` (z. B. `imap.ionos.de`), `adresse`. Zugangsdaten nur in
   `/etc/wohnmobil-scout/umgebung`: `SCOUT_POSTFACH_BENUTZER`, `SCOUT_POSTFACH_PASSWORT`.
3. Je Mandant `eingaenge → email → aktiv: true` in `mandant.yaml` und die Adresse erzeugen:
   `sudo -u scout .venv/bin/python scout.py eingang adresse KENNUNG`. Neu erzeugen (alte Adresse sofort ungültig):
   `… eingang adresse KENNUNG --neu --bestaetigt`.
4. Einmal von Hand: `sudo -u scout .venv/bin/python scout.py eingang abholen --einlesen`. Danach den Timer nach Freigabe einschalten:
   `cp betrieb/systemd/wohnmobil-scout-eingang.* /etc/systemd/system/ && systemctl daemon-reload &&
   systemctl enable --now wohnmobil-scout-eingang.timer` (alle 10 Minuten).

Zugeordnet wird nur über Kennung **und** geheimes Suffix; alles andere geht ohne Inhalt im Protokoll nach `daten/postfach-quarantaene/`
und wird nach `quarantaene_tage` (14) gelöscht. Mails nicht erkannter Absender (z. B. die Bestätigungsmail beim Einrichten einer
Weiterleitung) liegen beim Mandanten in `import/email/nicht_erkannt/`. Abgeholte Mails werden im Postfach gelöscht; eine Mail, die nicht
abgelegt werden konnte, bleibt dort und wird beim nächsten Lauf erneut versucht. Mails über 5 MB bleiben ungelesen im Postfach
(Meldung „zu groß“ im Protokoll) – von Hand löschen. Eine bekannt gewordene Eingangsadresse neu erzeugen (Absender ist fälschbar, ADR-071).

## 12. Konto-Mails

Einladungen, „Passwort vergessen“ (P8b-04) und später die E-Mail-Bestätigung (P8b-01, ADR-073). Der Versand ist aus, bis der Betreiber einen
Mailanbieter wählt (F17). Verkäufer werden darüber nie angeschrieben.

1. Beim Mailanbieter ein eigenes Postfach für den Absender anlegen (z. B. `konto@scout.example.de`) und einen AV-Vertrag abschließen.
2. DNS der Absender-Domain, Werte jeweils vom Anbieter:
   * **SPF:** ein TXT-Eintrag auf der Domain, z. B. `v=spf1 include:[ANBIETER] -all`. Es darf nur **einen** SPF-Eintrag geben.
   * **DKIM:** beim Anbieter einschalten und den genannten Eintrag `[selektor]._domainkey` anlegen.
   * **DMARC:** TXT-Eintrag `_dmarc`, zuerst `v=DMARC1; p=none; rua=mailto:[POSTFACH]`; stehen SPF und DKIM dauerhaft auf „pass“,
     auf `p=quarantine` und später `p=reject` verschärfen.
3. `config.local.yaml → konto_mails`: `aktiv: true`, `server`, `port`, `sicherheit` (`starttls` oder `ssl`), `absender`. Zugangsdaten nur in
   `/etc/wohnmobil-scout/umgebung`: `SCOUT_KONTOMAIL_BENUTZER`, `SCOUT_KONTOMAIL_PASSWORT`.
4. Testmail – die Variablen müssen dafür gesetzt sein; ein Befehl als `scout` sieht die Datei des Dienstes nicht, deshalb über systemd:
   `systemd-run --pipe --wait -p User=scout -p WorkingDirectory=/opt/wohnmobil-scout -p EnvironmentFile=/etc/wohnmobil-scout/umgebung
   /opt/wohnmobil-scout/.venv/bin/python scout.py kontomail test --an NAME@…`. In den Kopfzeilen der Mail SPF, DKIM und DMARC prüfen.
5. App neu starten. Zustand: `sudo -u scout .venv/bin/python scout.py kontomail status` (Anzahlen und Fehlerart, keine Adressen).

Die App versendet im Hintergrund; ist der Mailserver nicht erreichbar, wird nach 1, 5, 15, 60 und 240 Minuten erneut versucht, aber nie über
die Gültigkeit des Links hinaus. Bricht der Dienst genau während des Versands ab oder ist
die Warteschlange danach länger gesperrt, kann eine Mail doppelt ankommen. Wird der Versand ausgeschaltet, leert der nächste App-Start
die Warteschlange. Fehlen die Zugangsdaten, steht das beim Start im Protokoll und in `kontomail status`.

**Passwort vergessen:** Der Link auf der Anmeldeseite erscheint, sobald der Versand aktiv ist und `app → oeffentliche_url` eine https-Adresse
ist. Er hilft nur Zugängen mit hinterlegter E-Mail-Adresse: Sie wird bei einer Einladung per Mail und bei der
Freischaltung einer Registrierung übernommen, sonst trägt sie der Inhaber unter
„Zugänge“ ein oder der Betreiber mit `scout.py nutzer email NAME --email ADRESSE`. Bestehende Zugänge haben zunächst keine. Ohne Adresse hilft
wie bisher eine neue Einladung oder `scout.py nutzer passwort NAME`. Hinter einem Reverse-Proxy `app → vertrauter_proxy: true` setzen: Sonst
zählen alle Besucher als ein Absender, und 20 Anfragen sperren die Funktion für alle bis zu 24 Stunden.

**Zwei-Faktor-Anmeldung:** Inhaber schalten sie unter „Einstellungen → Zwei-Faktor-Anmeldung“ selbst ein. Die Uhr des Servers muss stimmen
(Abweichung höchstens 30 Sekunden, NTP). Sind Handy und Notfallcodes verloren, hilft nur `scout.py --mandant KENNUNG nutzer zwei-faktor-aus NAME`:
**vorher auf einem bekannten Weg prüfen, wer fragt** (Rückruf unter der hinterlegten Nummer). Ein neues Passwort oder eine Einladung schaltet
sie nicht aus. Beim Update kommt das Paket `segno` hinzu: `requirements.txt` neu installieren, bevor die App startet.

`daten/konto-mails.sqlite` enthält bis zum Versand Einmal-Links und gehört nicht in Sicherungen.

## 13. Mehrere Mandanten auf dem Server

Die mitgelieferten Dienste sind für **einen** Betrieb eingestellt. Im Mandantenbetrieb (`docs/MANDANTEN.md`) braucht es zwei Ergänzungen
(`systemctl edit …`), sonst kann die App nicht in `mandanten/` schreiben und **die Kundendaten werden nicht gesichert**:

```ini
# systemctl edit wohnmobil-scout-app
[Service]
ExecStart=
ExecStart=/opt/wohnmobil-scout/.venv/bin/python scout.py app --mandanten
ReadWritePaths=/opt/wohnmobil-scout/mandanten

# systemctl edit wohnmobil-scout-sicherung
[Service]
ExecStart=
ExecStart=/opt/wohnmobil-scout/.venv/bin/python scout.py sichern --alle-mandanten
ReadWritePaths=/opt/wohnmobil-scout/mandanten
```

`sichern --alle-mandanten` sichert das Kundenverzeichnis und alle Mandanten, nicht aber einen zusätzlichen Einzelbetrieb in `daten/`.
Alle `scout.py mandant …`-Befehle als Dienstbenutzer ausführen (`sudo -u scout …`), sonst gehören die Dateien root.

**Kundenverzeichnis zurückspielen:** App beenden, gewünschte Datei aus `mandanten/_sicherungen/` über `mandanten/plattform.sqlite` kopieren
(vorher die alte Datei umbenennen), `scout.py mandant abgleich`, App starten. Name und Adressen kommen dabei aus den Ordnern; Status, Tarif
und Zustimmungen nur aus der Sicherung.

## 14. Registrierung neuer Kunden (P8b-03)

Nur für den SaaS-Betrieb. Eigener Dienst (`scout.py plattform`, 127.0.0.1:8775), ausgeliefert **ausgeschaltet**. Er startet erst, wenn alles
Folgende erledigt ist; fehlt etwas, nennt er es und beendet sich.

1. **Domain (F16):** DNS-Einträge `scout.example.de` und `*.scout.example.de` auf den Server.
2. **Konto-Mails** eingerichtet und getestet (Abschnitt 12).
3. **Rechtstexte:** Entwürfe aus `docs/recht/` anwaltlich prüfen lassen, Platzhalter ersetzen und als eigene Dateien ablegen, z. B. in
   `/opt/wohnmobil-scout/recht/`. Je Text `datei` und `version` eintragen, dann `texte_geprueft: true`. Solange ein Text noch einen
   Platzhalter wie `[ANBIETER]` oder das Wort „ENTWURF“ enthält, startet der Dienst nicht. Dargestellt werden Überschriften (`#`) und
   Absätze; Tabellen erscheinen als Text.
4. **`config.local.yaml` → `plattform`:** `oeffentliche_url`, `kunden_domain`, `vertrauter_proxy: true`, `impressum`, optional
   `betreiber_email` (Hinweis bei jeder Registrierung), zuletzt `aktiv: true`.
5. **Dienst:** `wohnmobil-scout-plattform.service` kopieren und einschalten. Die App läuft daneben im Mandantenbetrieb (Abschnitt 13).
6. **Caddy:** auskommentierte Blöcke am Ende von `betrieb/Caddyfile`. Bevor Caddy ein Zertifikat holt, fragt es `/tls-pruefung`, ob es den
   Kunden gibt; dieser Weg antwortet nur auf dem Server selbst.

**Neue Kunden freischalten** (als Dienstbenutzer):

```bash
sudo -u scout .venv/bin/python scout.py registrierung liste
sudo -u scout .venv/bin/python scout.py registrierung freigeben 7                     # Kennung aus dem Firmennamen
sudo -u scout .venv/bin/python scout.py registrierung freigeben 7 --kennung mueller   # oder selbst gewählt, später nicht änderbar
sudo -u scout .venv/bin/python scout.py registrierung ablehnen 7 --bestaetigt         # löscht den Antrag, ohne Mail
```

Der Kunde bekommt die Adresse per Mail und meldet sich mit seinem Namen und dem gewählten Passwort an. Bricht die Freischaltung ab, denselben
Befehl wiederholen; bis sie vollständig ist, wird der Mandant nicht bedient. Bei `freigabe_noetig: false` entfällt der Schritt.

**Texte ändern:** neue Datei, `version` erhöhen, Registrierungsdienst **und App** neu starten. Gespeichert wird je Kunde die Version mit einem Prüfwert des Inhalts –
**jede verwendete Fassung aufbewahren**, sonst lässt sich nicht belegen, wozu zugestimmt wurde. Kunden, die online zugestimmt haben, werden
nach der Anmeldung um Zustimmung zur neuen Fassung von AGB und AV-Vertrag gebeten (P8c-05). Mit `ab: 2027-03-01` am Text können sie bis zu
diesem Tag verschieben, ohne `ab` nicht; schon eine kleine Korrektur am Text zählt als neue Fassung. Die Mitteilung in Textform (AGB-Entwurf
§ 11) verschickt der Betreiber selbst. `/betrieb` zeigt, bei wem die Zustimmung offen ist.

## 15. Betreiber-Verwaltung (P8b-07)

Eigener Dienst (`scout.py betrieb`, 127.0.0.1:8785) zum Freischalten, Sperren und Überblicken der Kunden. **Nie in Caddy eintragen.**

1. **Zugang anlegen** (Passwort mindestens 12 Zeichen, wird abgefragt); ohne Zugang startet der Dienst nicht:
   `sudo -u scout .venv/bin/python scout.py betrieb zugang NAME`
2. **Dienst:** `wohnmobil-scout-betrieb.service` kopieren und einschalten.
3. **Von anderen Geräten nur über Tailscale**, auf eigenem Port neben der Team-App: `tailscale serve --bg --https=8443 8785`, dazu in
   `config.local.yaml` → `betrieb` → `oeffentliche_url: https://<server>.<tailnet>.ts.net:8443`. Andere Adressen lehnt das Programm ab, ebenso
   Anfragen über `tailscale funnel`. Jedes Gerät im Tailnet erreicht die Anmeldeseite; wer das einschränken will, nutzt die Tailscale-ACLs.
   Über Tailscale haben alle Geräte dieselbe Absenderadresse: Fehlversuche eines Geräts können die Anmeldung für 15 Minuten für alle sperren;
   die Befehle auf dem Server gehen weiter.
4. **Passwort vergessen oder Zugang entziehen:** Schritt 1 wiederholen bzw. `betrieb zugang-loeschen NAME`; offene Sitzungen enden sofort.

Ohne Oberfläche gehen auch `betrieb sperren KENNUNG`, `betrieb entsperren KENNUNG` und `betrieb protokoll`. Das Protokoll hält jede Aktion und
jede Anmeldung fest und lässt sich über das Programm nicht ändern.

**Update auf P8b-07:** `plattform.sqlite` wird einmalig erweitert (Sicherung in `mandanten/_sicherungen/`). Vorher App, Portal, Registrierung und
Timer anhalten und danach gemeinsam neu starten: Ein noch laufender alter Prozess kann das erweiterte Verzeichnis nicht lesen und
**beachtet Sperren nicht**.

## 16. Fristen der Kunden (P8b-08, P8c-01/02)

1. **Fristen und Tarife** in `config.local.yaml` festlegen (Abschnitte `kunden` und `tarife`, Erklärung in `config.yaml` und `docs/MANDANTEN.md`)
   und mit den AGB abstimmen. App, Registrierung und Betreiber-Verwaltung danach neu starten.
2. **Probelauf von Hand:** `sudo -u scout .venv/bin/python scout.py betrieb wartung` nennt jeden Wechsel und fällige Löschungen.
3. **Täglich** (erst nach diesem Probelauf): `systemctl enable --now wohnmobil-scout-wartung.timer`. Der Timer löscht nie.
4. **Fällige Löschungen** zeigt die Betreiber-Verwaltung. Vor dem Löschen klären, ob der Kunde seine Daten hat; danach Außer-Haus-Kopien prüfen
   und App und Portal neu starten.

**Update:** `plattform.sqlite` wird einmalig auf v4 erweitert (Sicherung in `mandanten/_sicherungen/`). Wie bei Abschnitt 15 alle Dienste und
Timer anhalten und gemeinsam neu starten. Bestehende Kunden bleiben aktiv, ohne Frist und ohne Tarif.

## 17. Bezahlung über Stripe (P8c-03/04)

Ab Werk aus. Erst vollständig im Testmodus von Stripe einrichten und prüfen, dann mit den Kennungen des Echtbetriebs wiederholen.

**Bei Stripe (Betreiber):**

1. Konto anlegen, Firmendaten und Bankkonto hinterlegen, SEPA-Lastschrift und Banküberweisung einschalten. PayPal einschalten und dort
   zusätzlich **wiederkehrende Zahlungen** beantragen.
2. Je Tarif ein Produkt mit wiederkehrendem Preis in Euro anlegen (`price_…`) und einen Steuersatz (`txr_…`), passend zu „zuzüglich“ oder
   „enthalten“ beim Preis.
3. Kundenportal einrichten: Zahlungsart, Rechnungsdaten und Rechnungen erlauben, **Kündigung und Tarifwechsel ausschalten**. Gekündigt wird in der App.
4. Für fehlgeschlagene Zahlungen einstellen, dass das Abo **überfällig oder unbezahlt bleibt** und nicht storniert wird; Rechnungen und
   Zahlungserinnerungen per E-Mail einschalten.
5. Eingeschränkten Schlüssel (`rk_…`) anlegen. Schreiben: Customers, Checkout Sessions, Subscriptions, Customer portal. Lesen: Prices, Tax
   Rates, Invoices.
6. Webhook auf `https://scout.example.de/api/stripe` anlegen, mit den Ereignissen `customer.subscription.created`, `.updated`, `.deleted`,
   `checkout.session.completed`, `invoice.paid`, `invoice.payment_failed`, `invoice.overdue`. Der Dienst `wohnmobil-scout-plattform` muss laufen.

**Auf dem Server:**

1. `SCOUT_STRIPE_SCHLUESSEL` und `SCOUT_STRIPE_WEBHOOK` in `/etc/wohnmobil-scout/umgebung` eintragen, nie in `config.local.yaml` oder den Chat.
2. In `config.local.yaml` unter `zahlung` die Preise je Tarif, den Steuersatz und `aktiv: true` setzen.
3. `scout.py zahlung pruefen` (liest nur) zeigt Betriebsart, Preise und Steuersatz. Danach App, Plattform-Dienst und Betreiber-Verwaltung neu starten.
4. Der Wartungs-Timer (Abschnitt 16) muss laufen: Er gleicht verlorene Meldungen ab und beendet Abos nach dem Vertragsende.
5. Zeitzone des Servers auf `Europe/Berlin` stellen (`timedatectl set-timezone Europe/Berlin`): Fristen und Vertragsende richten sich danach.
6. Abschalten: `aktiv: false` verhindert nur neue Bestellungen. **Den Schlüssel erst entfernen, wenn kein Abo mehr läuft**; sonst kann die App
   Abos nicht mehr beenden, und die Wartung meldet Fehler.
7. Nach dem Löschen eines Kunden bleiben Name, Anschrift und Rechnungen bei Stripe. Nach Ablauf der Aufbewahrungsfrist dort von Hand löschen.
8. Vom Test- in den Echtbetrieb: Testkunden mit `scout.py zahlung trennen KENNUNG --bestaetigt` lösen, bevor der echte Schlüssel eingetragen wird.

**Im Testmodus prüfen (bisher nicht geprüft, nur nachgebildet):**

- [ ] Bestellung mit Lastschrift, PayPal und Überweisung; Rechnung mit Bankverbindung kommt per E-Mail (Kontoland DE für das Abo angenommen?)
- [ ] Bestellung während der Testzeit: Erste Abbuchung am Tag nach der Testzeit
- [ ] Fehlgeschlagene Lastschrift und überfällige Rechnung: Status „Zahlung überfällig“, nach Zahlung wieder aktiv
- [ ] Kündigung setzt das Ende bei Stripe, **die Rücknahme entfernt es wieder** (leerer Wert für `cancel_at`)
- [ ] Beenden mitten im bezahlten Zeitraum: Entstehen Gutschriften oder zusätzliche Rechnungsposten?
- [ ] Rückbuchung einer Lastschrift: Wie meldet Stripe sie, was wird aus Rechnung und Abo?
- [ ] Ältere offene Bezahlseite ist nach einer neuen Bestellung ungültig
- [ ] Steuer und Pflichtangaben auf der Rechnung (mit dem Steuerberater), Rechte des eingeschränkten Schlüssels reichen aus

**Steuern:** Stripe stellt Rechnungen als PDF aus, keine XRechnung/ZUGFeRD. Ab wann Sie E-Rechnungen ausstellen müssen (nach heutigem Stand
2027 oder 2028, je nach Umsatz), klärt der Steuerberater.

**Update:** `plattform.sqlite` wird einmalig auf v5 erweitert (Sicherung in `mandanten/_sicherungen/`). Alle Dienste und Timer anhalten und
gemeinsam neu starten.

## Nicht geprüft

Die Vorlagen sind nicht auf einem echten Server getestet. Geprüft ist nur die Syntax der systemd-Dateien (`systemd-analyze verify`,
ohne installiertes Programm) und was `tests/test_serverbetrieb.py` beschreibt (Inhalt der Vorlagen, Health-Check). **Nicht geprüft:**
`caddy validate` (insbesondere die `ip_mask`-Syntax der Debian-Version), Zertifikatsbezug, `logrotate`, Tailscale (Kopfzeilen, Zusammenspiel
mit Caddy auf Port 443), die Blöcke zur Registrierung samt On-Demand-TLS (Abschnitt 14), `tailscale serve --https=8443` samt Funnel-Kopfzeile (Abschnitt 15) und die Härtungsoptionen (`ProtectSystem=strict` u. a.) im laufenden Betrieb.
