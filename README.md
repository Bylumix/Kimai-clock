# Kimai Stempeluhr für Home Assistant

Eine Home-Assistant-Integration für ein gemeinsames Tablet als Kiosk-Stempeluhr. Die Mitarbeiter wählen **Kommen** oder **Gehen**, tippen ihr Profil an und bestätigen mit einem persönlichen vierstelligen PIN. Kommen startet eine laufende Kimai-Zeiterfassung. Gehen stoppt die laufenden Erfassungen des ausgewählten Kimai-Benutzers.

## Funktionen

- Eigene Stempeluhr-Seite in der Home-Assistant-Seitenleiste
- Dezente Touch- und Ansichtsanimationen mit Unterstützung für reduzierte Bewegung
- Mitarbeiterprofile werden aus der Kimai-API geladen und im Admin-Optionsdialog Kimai-Benutzern zugeordnet
- Pro Mitarbeiter ein gehashter PIN; Klartext-PINs werden nicht gespeichert
- Standardprojekt, Aktivität und Beschreibung lassen sich in der Integration einstellen
- Kommen wird blockiert, wenn bereits eine Erfassung läuft
- Gehen stoppt alle laufenden Einträge des gewählten Profils
- Statussensor mit Einstempelstatus und heutiger Arbeitszeit
- PIN-Sperre für 60 Sekunden nach fünf Fehlversuchen
- Home-Assistant-Dienste für Automationen und eigene Dashboards

## Installation

Kopiere den Ordner `custom_components/kimai_clock` in das `custom_components`-Verzeichnis deiner Home-Assistant-Konfiguration. Der Zielpfad sieht dann zum Beispiel so aus:

```text
/config/custom_components/kimai_clock/manifest.json
```

Starte Home Assistant neu. Öffne anschließend **Einstellungen → Geräte & Dienste → Integration hinzufügen** und suche nach **Kimai Stempeluhr**.

## Kimai vorbereiten

Erstelle in Kimai einen API-Token für einen Benutzer, der die Kioskbuchungen stellvertretend ausführen darf. Der Token wird in Kimai im Benutzerprofil erstellt; er ist nicht das normale Passwort. Verwende als URL die Basisadresse, zum Beispiel `https://kimai.example.org`. Auch eine eingetragene API-Adresse mit `/index.php/api` wird automatisch auf die Basisadresse normalisiert. Wenn der Standardpfad mit HTTP 404 antwortet, probiert die Integration es zusätzlich mit `/index.php/api`.

Der API-Benutzer braucht Zugriff auf die sichtbaren Benutzer, Projekte und Aktivitäten sowie passende Rechte für Zeiterfassungen anderer Benutzer. In Kimai sind insbesondere `view_user`, `view_other_timesheet`, `create_other_timesheet`, `start_other_timesheet` und `stop_other_timesheet` relevant. Team- und Projektzuordnungen können den Zugriff weiter einschränken. Kimai muss über HTTPS erreichbar sein, wenn der Token über ein Netzwerk übertragen wird.

Referenzen: Kimais [REST-API und Bearer-Token](https://www.kimai.org/documentation/rest-api.html) und [Rollen/Berechtigungen](https://www.kimai.org/documentation/permissions.html).

Beim Einrichten wählst du ein Standardprojekt und eine Aktivität. Danach öffnest du die Optionen der Integration und fügst Mitarbeiterprofile hinzu. Die Auswahlliste wird bei diesem Schritt frisch aus Kimai geladen. Ein Profil kann mit einem eigenen Anzeigenamen und PIN versehen werden.

Zum Ändern eines PINs entfernst du das Profil in den Optionen und fügst es anschließend mit dem neuen PIN erneut hinzu.

> Die API liefert die Kimai-Benutzerliste, erzeugt aber nicht automatisch Home-Assistant-Benutzer oder Profile. Das Zuordnen eines Kimai-Benutzers zu einem Kioskprofil bleibt eine Adminentscheidung.

## Kiosk benutzen

Nach der Einrichtung erscheint **Stempeluhr** in der Home-Assistant-Seitenleiste. Öffne diese Seite auf dem Tablet und aktiviere im Browser oder auf dem Gerät den Vollbild-/Kioskmodus. Die Oberfläche passt sich an Touchscreens und kleinere Displays an. Ein zusätzliches Lovelace-Plugin oder eine manuelle Dashboard-Ressource ist nicht nötig.

## Statussensor

Die Integration stellt `sensor.kimai_stempeluhr_status` bereit. Das Attribut `profiles` enthält Anzeigename, Kimai-Benutzer-ID, Einstempelstatus, Startzeit und die für heute berechnete Zeit. PIN-Hashes und API-Token werden nicht in Sensorattributen veröffentlicht.

Bei einer fehlgeschlagenen Verbindung zeigt die Stempeluhr den letzten API-Fehler unter **Verbindungsfehler im Detail** an. Bereits eingerichtete Profile bleiben auch dann sichtbar, wenn Kimai vorübergehend nicht erreichbar ist.

## Dienste

Die beiden Dienste können auch aus Automationen aufgerufen werden:

- `kimai_clock.clock_in`
- `kimai_clock.clock_out`

Beide erwarten `profile_id` (Kimai-Benutzer-ID) und `pin`. `clock_in` nimmt optional `description` entgegen. Der Dienstaufruf ohne gültigen PIN wird abgewiesen.

## Kimai API

Die Integration nutzt Kimais offizielle JSON API mit Bearer-Token-Authentifizierung. Benutzer, Projekte und Aktivitäten werden über die Kimai API abgerufen. Zeiterfassungen werden über die Timesheet-Endpunkte gestartet und gestoppt.
