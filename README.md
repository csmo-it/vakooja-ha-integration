# Vakooja für Home Assistant

Custom Integration, die die Vakooja GPS-Tracker eines Kontos in Home Assistant bringt: Status jedes Trackers und seine aktuelle Position als `device_tracker`, nutzbar auf der Karte, in Zonen-Automationen und für Personen.

Datenquelle ist die API der [Vakooja-Webapp](https://github.com/csmo-it/vakooja-webapp), angemeldet mit E-Mail und Passwort des Vakooja-Kontos. Die Integration liest nur, sie ändert nichts an Trackern oder Konto.

## Was in Home Assistant ankommt

Pro Tracker ein Gerät (Name aus dem Dashboard, Seriennummer, Firmware, Modell *GPS Tracker* oder *GPS Tracker Lite*) mit diesen Entitäten:

| Entität | Typ | Inhalt |
| --- | --- | --- |
| `device_tracker.<name>` | GPS-Tracker | Neueste Position. Der Zustand (`home`, `not_home`, Zonenname) kommt aus den Zonen in Home Assistant. Attribute: Adresse, Zeit der Position, Seriennummer, Höhe/Geschwindigkeit/Richtung, wenn die Firmware sie sendet |
| `binary_sensor.<name>_online` | Konnektivität | An, wenn das letzte Signal (Position oder Lebenszeichen) jünger als die Online-Schwelle ist; deaktivierte Tracker sind immer aus |
| `binary_sensor.<name>_gps_fix` | | Aus, wenn sich der Tracker zuletzt ohne GPS-Fix gemeldet hat (Firmware ab 1.0.13) |
| `sensor.<name>_status` | Enum | Aktiv, Deaktiviert, Nicht zugeordnet, … |
| `sensor.<name>_letztes_signal` | Zeitstempel | Letzter Kontakt des Trackers |
| `sensor.<name>_letzte_position` | Zeitstempel | Zeit der neuesten Position |
| `sensor.<name>_adresse` | Text | Adresse der neuesten Position (wenn die Webapp Geocoding aktiv hat) |
| `sensor.<name>_gps_status` | Enum, Diagnose | Standort verfügbar, Kein GPS-Fix, Keine Uhrzeit für GPS, … |
| `sensor.<name>_ohne_gps_fix_seit` | Zeitstempel, Diagnose | Seit wann ohne Fix |
| `sensor.<name>_firmware` | Diagnose | Firmware-Version |
| LTE-Signalstärke, Verbindung (LTE/WLAN/LoRaWAN), wartende Positionen, gespeicherte Positionen | Diagnose, standardmäßig aus | Die Webapp liefert die ersten drei nur bei einem Lebenszeichen ohne GPS-Fix |

Tracker, die später im Konto hinzukommen, erscheinen beim nächsten Abruf automatisch. Tracker, die nicht mehr im Konto sind, werden unavailable und lassen sich in Home Assistant unter dem Gerät löschen.

Die Entity-IDs entstehen aus der Sprache, in der Home Assistant beim Einrichten läuft (oben deutsch); auf Englisch heißen sie z. B. `sensor.<name>_last_signal`.

Das Vakooja-Logo bringt die Integration selbst mit (`custom_components/vakooja/brand/`). Home Assistant zeigt es ab Version 2026.3 in der Integrationsliste und auf der Integrationsseite; ältere Versionen zeigen an seiner Stelle einen Platzhalter.

## Installation

### HACS

1. HACS → Integrationen → Menü → *Benutzerdefinierte Repositories* → `https://github.com/csmo-it/vakooja-ha-integration`, Kategorie *Integration*. Solange das Repository privat ist, braucht HACS Lesezugriff darauf.
2. *Vakooja* installieren, Home Assistant neu starten.

### Manuell

Den Ordner `custom_components/vakooja` nach `<config>/custom_components/vakooja` kopieren und Home Assistant neu starten.

## Einrichtung

*Einstellungen → Geräte & Dienste → Integration hinzufügen → Vakooja*:

- **Serveradresse**: die Adresse des Vakooja-Dashboards, die man im Browser öffnet (die API liegt am selben Host). Nicht `api.vakooja.app`: der öffentliche Proxy dort leitet nur den Geräte-Ingest weiter.
- **E-Mail / Passwort**: Vakooja-Konto. Am besten ein eigenes Konto für Home Assistant, dem die Tracker gehören, oder das eigene.
- **SSL-Zertifikat prüfen**: nur für einen eigenen Server mit selbstsigniertem Zertifikat ausschalten.

Ein Konto pro Server lässt sich einmal einrichten; mehrere Konten oder Server gehen als mehrere Einträge.

Später änderbar:

- **Optionen**: Abfrageintervall (Standard 60 s, 30 bis 3600 s) und Online-Schwelle (Standard 60 min, 5 bis 1440 min). Die Schwelle größer als das Sendeintervall der Tracker wählen: LTE-Tracker senden standardmäßig alle 5 min, der Lite (LoRaWAN) alle 15 min.
- **Neu konfigurieren**: andere Serveradresse, gleiches Konto.
- **Passwort geändert**: Home Assistant fragt von selbst nach dem neuen Passwort.

## Wie die Integration die API nutzt

- Anmeldung über `POST /api/auth/login`. Das Token läuft nach `JWT_EXPIRES_IN` ab (Standard 12 h); die Integration meldet sich kurz vorher neu an und auch dann, wenn der Server das Token ablehnt (z. B. nach neuem `JWT_SECRET`). Erst wenn die Anmeldung selbst scheitert, fragt Home Assistant nach dem Passwort.
- Jeder Abruf holt `GET /api/devices`. Die neueste Position (`GET /api/locations?device_id=…&limit=1`) wird nur geholt, wenn sich `last_location_at` eines Trackers geändert hat. Ohne neue Positionen kostet ein Abruf eine Anfrage.
- Die Webapp begrenzt die allgemeine API auf 300 Anfragen pro 15 Minuten und IP (`RATE_LIMIT_API_*`). Bei 60 s Intervall braucht die Integration 15 Anfragen plus eine pro neuer Position. Teilt sich Home Assistant die öffentliche IP mit Browsern, die das Dashboard offen haben, zählen deren Anfragen mit. Bei `429` wartet die Integration das `Retry-After` ab.
- Fehlgeschlagene Anmeldungen sind auf 5 pro 15 Minuten begrenzt; danach zeigt die Einrichtung „Zu viele Versuche“.
- Positionen gibt die Webapp nur ab der Aktivierung des Trackers im Konto heraus, wie im Dashboard.

## Entwicklung

```bash
python3.13 -m venv .venv
.venv/bin/pip install -r requirements_test.txt ruff
.venv/bin/pytest
.venv/bin/ruff check custom_components tests && .venv/bin/ruff format --check custom_components tests
```

Die Tests laufen gegen einen nachgebauten Vakooja-Server (`tests/conftest.py`, Antworten wie in `routes/*.js` und `services/*-service.js` der Webapp). CI (`.github/workflows/ci.yml`) prüft zusätzlich mit hassfest und der HACS-Action.

Aufbau:

- `api.py`: API-Client ohne Home-Assistant-Abhängigkeit (Login, Token-Erneuerung, Fehlerklassen, Datenmodell)
- `coordinator.py`: Abruf aller Tracker, Position nur bei Änderung, Geräteregister bei Umbenennung/Firmware
- `device_tracker.py`, `sensor.py`, `binary_sensor.py`: Entitäten
- `config_flow.py`: Einrichtung, erneute Anmeldung, Neu konfigurieren, Optionen
- `diagnostics.py`: Diagnose-Download ohne Zugangsdaten, Koordinaten und Adressen
- `brand/`: Logo und Icon, hell und dunkel, jeweils in einfacher und doppelter Auflösung

Die Bilder in `brand/` entstehen aus dem Logo der Webapp (`public/brand/` in `vakooja-webapp`, dort von `docs/brand/tools/build_logo.py` erzeugt). Das Icon ist der Vakooja-Pin, das Logo ist Pin plus Schriftzug. Die `dark_`-Varianten nutzen dieselben Farben wie die Webapp auf dunklem Grund. Ändert sich das Logo der Webapp, die PNGs neu rendern:

```bash
.venv/bin/pip install playwright pillow && .venv/bin/playwright install chromium
.venv/bin/python scripts/build_brand.py ../vakooja-webapp/public/brand
```
