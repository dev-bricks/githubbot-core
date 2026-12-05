# githubbot-core

## Explizite Schreibautorität

**Bewusste Vertragsänderung:** Der Paketdefault erlaubt keine entfernten
Schreibwirkungen mehr, auch keine Issue-Labels oder Kommentare. Lesen und
Vorschauen bleiben nutzbar; ungebundene Aktionen werden als gesperrt ausgewiesen.
Zusätzlich zu bisherigen Permissions, Schaltern, Review-/Headprüfungen und
Receipts braucht ein Schreibprofil ausdrücklich `permissions.write_owners`
(beispielsweise `["example-org"]`) und `multi_bot.merge_account`
(beispielsweise `"example-bot"`) als erwartetes GitHub-Konto.

Fehlende Ownerbindung oder `null` bedeutet ungebunden und gesperrt; `[]` bindet
ein endgültig leeres Ceiling. Die erste explizite Liste bindet das Profil.
Spätere Schichten dürfen sie nur beibehalten oder verengen, niemals zurücksetzen
oder erweitern. Gültig sind exakte ASCII-Ownernamen ohne Wildcards, URLs, Pfade,
Codierung oder normalisierte Duplikate. Groß-/Kleinschreibung wird normalisiert.
Ein ausdrücklich konfigurierter Kontowechsel erweitert den Ownerscope nicht und
benötigt eine neue Vorschau. Der Core wechselt selbst keine Zugangsdaten.

Die zentrale Prüfung gilt auch für direkte CLI-/Starter-/Python-Applyaufrufe ohne
Wrapper. Vor jeder Executorwirkung werden erwartetes Konto und tatsächliche
Repositoryidentität geprüft. Ownerceiling und Konto sind im Planhash gebunden;
nach Änderungen ist eine alte Applyfreigabe ungültig. Eingaben werden beim
Aufruf kopiert, bisherige Aktions-Receipt-IDs bleiben für Dubletten stabil.

Opaque GraphQL-Mutationen, unbekannte Targetverträge und unklare Rawwrites sind
gesperrt. Raw `api.request` unterstützt nur POST auf ausdrücklich gebundene
`repos/OWNER/REPO/issues/NUMMER/comments` oder `.../labels` sowie PUT/DELETE auf
`user/starred/OWNER/REPO` mit derselben Repo-/Kontoprüfung, weiterhin mit den
bisherigen API-Präfix-/Permissionsgates. Kritische PR-/Git-/Actionswirkungen
bleiben auf ihren bestehenden getypten Verträgen; Rawtransport umgeht keine
Review-/Headgates, publiziert keine Releases und erzwingt keine Refänderungen.
Dies ist keine pauschale Kompatibilitätszusage für beliebige Plugintransporte.

Private Ownerlisten, Konten oder Profile und Runtimeinstallationen werden nicht
mitgeliefert. Adapter müssen das explizite Profil in jeden Preview-/Applyaufruf
übernehmen. Das Modulmanifest beschreibt nur Quellfähigkeiten, keine Start-,
Installations- oder Veröffentlichungsfreigabe.

<p align="center"><img src="assets/banner.png" width="100%" alt="githubbot-core Banner"></p>

[English](README.md) | **Deutsch**

Neutraler, installierbarer Kern für die Pflege von GitHub-Repositories: Issue-Triage,
Duplikaterkennung, Pull-Request-Zusammenfassungen, lesende Berichte zu Gesundheit, Traffic und
Sternen, ein Vorschau-/Ausführungsvertrag für jede Schreibaktion, eine Plugin-Schnittstelle (SPI)
und signierte Exact-SHA-Review-Belege. Reine Python-Standardbibliothek, keine Laufzeitabhängigkeiten.

> Status: Alpha (0.3.0). Verbindlich sind CLI, JSON-Ergebnishülle und SPI-Version 1; alles andere
> kann sich noch ändern.

## Funktionen

- **Triage** – ordnet offene Issues über konfigurierbare Stichwortkriterien ein und plant Labels
  und Auto-Kommentare (mit unsichtbarem Marker, damit nie doppelt kommentiert wird).
- **Duplikate** – Jaccard-Ähnlichkeit auf Wort-Tokens, offline auf einer JSON-Datei.
- **Pull-Request-Zusammenfassung** – Größenprüfung und Zusammenfassung; projektspezifische
  Policy-Prüfungen kommen ausschließlich aus Plugins.
- **Berichte** – Dependabot, Actions, Issues, PRs, Code- und Secret-Scanning, Traffic (14 Tage)
  und Sterne-Rangliste. Nur lesend.
- **Vorschau / Ausführen** – ohne `--apply` wird nichts geschrieben. Jede Schreibaktion ist eine
  `Action`, wird gegen eine Rechteobergrenze geprüft und hinterlässt einen Beleg. Mit einem
  Belegspeicher überspringen Wiederholungsläufe bereits ausgeführte Aktionen.
- **Plugin-SPI** – Erweiterungen schlagen Aktionen vor oder ergänzen PR-Prüfungen über einen
  Entry Point. Eine fehlende Erweiterung wird als „nicht verfügbar“ gemeldet; der Kern läuft weiter.
- **Credential-Adapter** – Tokens kommen zur Laufzeit aus `GH_TOKEN` / `GITHUB_TOKEN` oder
  `gh auth token`. Nichts wird gespeichert oder mitgeliefert.
- **Review-Gate** – signierte (OpenSSH), befristete Belege, gebunden an Repository, PR-Nummer und
  den exakten Head-SHA; geprüft von einem GitHub-Actions-Workflow, der nie PR-Code ausführt.

## Installation

Voraussetzungen: Python 3.10+, die [GitHub CLI](https://cli.github.com/) (`gh auth login`) für
Befehle mit GitHub-Zugriff, OpenSSH `ssh-keygen` für Review-Gate-Signaturen.

```bash
pip install git+https://github.com/dev-bricks/githubbot-core.git
githubbot-core --version
githubbot-core doctor
```

Aus einem Checkout: `pip install .` (Entwicklung: `pip install -e ".[dev]"`).

## Verwendung

```bash
# Lesende Berichte
githubbot-core health --repo owner/repo --repo owner/other
githubbot-core traffic --repo owner/repo
githubbot-core stars --repo owner/repo

# Triage: Vorschau (Standard) -> genau diesen Plan ausführen
githubbot-core triage --repo owner/repo
githubbot-core --json triage --repo owner/repo            # plan_sha256 notieren
githubbot-core triage --repo owner/repo --apply --expect-plan <plan_sha256> --receipts receipts.jsonl

# Offline-Helfer (JSON-Datei im gh- oder REST-Issue-Format)
githubbot-core classify --input issues.json
githubbot-core duplicates --input issues.json --threshold 0.8

# Pull-Request-Zusammenfassung (+ Prüfungen installierter Plugins)
githubbot-core review-pr --repo owner/repo --pr 12

# Plugins und Systemagent-Vorlage
githubbot-core plugins
githubbot-core --json system-agent
githubbot-core run <plugin> [--plugin-arg ...] [--apply]
```

`python -m githubbot_core ...` funktioniert genauso.

### JSON-Vertrag

Mit `--json` gibt jeder Befehl genau eine Hülle aus:

```json
{"schema": "githubbot-core.result/v1", "command": "triage", "ok": true,
 "mode": "preview", "data": {"plan_sha256": "…", "actions": [], "writes": 0}, "errors": []}
```

`mode` ist `read`, `preview` oder `apply`. Exit-Codes: `0` ok, `1` Laufzeitfehler (z. B. GitHub
nicht erreichbar oder Schreibaktion fehlgeschlagen), `2` Konfigurations- oder Aufruffehler,
`3` Plugin nicht verfügbar.

Die Python-API ist das Paket selbst: `githubbot_core.triage.IssueTriage`,
`githubbot_core.actions.preview/apply`, `githubbot_core.health.RepoHealthCollector`,
`githubbot_core.plugins`, `githubbot_core.review_gate`, `githubbot_core.credentials`.

### Systemagent-Vorlage

`githubbot-core --json system-agent` gibt die neutrale, mit dem Paket ausgelieferte Agentenvorlage aus
(Schema `githubbot-core.system-agent/v1`): `version` (Paketversion), `sha256` über das kanonische JSON von `{schema, id, blueprint}` (nachrechenbar aus der Ausgabe),
`capability`, die wirksamen `permissions` und ein `blueprint` mit den Feldnamen des
Agent-Studio-Blueprint-Payloads (Persona, Rolle, Contractus, Governance, Skills). Die Vorlage
existiert nur dort, wo das Paket installiert ist. Konsumenten binden einen Agenten an `version` +
`sha256` und überschreiben bei einer neueren Vorlage keine bestehende Agentenkonfiguration.

## Konfiguration und Rechte

Die mitgelieferten Standardwerte (`githubbot_core/default_config.json`) werden durch
`--config datei.json`-Schichten in Reihenfolge ergänzt (etwa ein Profil, danach eine hostlokale
Datei). Gewöhnliche Schlüssel werden zusammengeführt, spätere Schichten gewinnen.
Rechteobergrenzen sind anders: Eine spätere Schicht darf `permissions.ceiling` und
`permissions.api_write_prefixes` nur **einengen**; ein Erweiterungsversuch ist ein Fehler, keine
stille Überschreibung. `permissions.enabled` muss innerhalb der Obergrenze bleiben.

| Aktionsart | Standard | Ausführung |
|---|---|---|
| `issue.add_labels` | aktiv | `POST /repos/{repo}/issues/{n}/labels` |
| `issue.comment` | aktiv | `POST /repos/{repo}/issues/{n}/comments` |
| `api.request` | aus | beliebige Schreibmethode auf einem Endpunkt, der mit einem Eintrag aus `permissions.api_write_prefixes` beginnt |
| `pr.merge` | aus | liest den PR frisch (offen, exakter `sha`, Default-Base, kein Draft, `mergeable_state` clean, konfiguriertes Merge-Konto), `PUT …/pulls/{n}/merge` mit `sha`, liest `merged` zurück |
| `pr.ready` | aus | liest den Draft am exakten `sha` frisch, GraphQL `markPullRequestReadyForReview`, liest zurück |
| `pr.review` | aus | veröffentlicht `COMMENT`, `APPROVE` oder `REQUEST_CHANGES` über `POST …/pulls/{n}/reviews`, mit verpflichtendem `sha` und Text; prüft Konto und liest Review-ID, Autor, Commit, Text und Zustand zurück |
| `pr.close` | aus | schließt nur einen PR, dessen exakter Head im gebundenen aktuellen Default-Branch (per Commit-Verlauf, bei Squash-/Neuschreib-Merges per Inhaltsgleichheit aller berührten Dateien, vollständige Dateiliste, ungekürzte Bäume, Beleg im Receipt) nachweislich enthalten ist; braucht explizite Repository-Liste, konfiguriertes Konto und Rücklesen des geschlossenen Zustands |
| `actions.dispatch` | aus | `POST …/actions/workflows/{workflow}/dispatches` für einen aktiven Workflow |
| `actions.rerun` | aus | `POST …/actions/runs/{id}/rerun` für einen abgeschlossenen Lauf des exakten `sha`, nie aus Forks |
| `pr.create` | aus | `POST …/pulls` von einem Branch mit Bot-Präfix auf den Default-Branch |
| `git.push_branch` | aus | `git push origin <sha>:refs/heads/<branch>` ohne Force, nur Bot-Präfix (`typed_actions.push_branch_prefix`, Standard `bot/`), nie der Default-Branch. Benötigt `multi_bot.merge_account` und den vorhandenen `GH_TOKEN`-Credential-Reader; derselbe Token wird vor Git gegen dieses Konto geprüft. Zulässig ist genau eine passende HTTPS-Fetch- und Push-URL auf `github.com/<owner>/<repo>`. AskPass gilt nur für den Aufruf und schaltet Credential-Helper-Fallbacks ab; das Rücklesen muss exakt SHA und Ref bestätigen. |

Die acht getypten Aktionen stehen in der Standard-Obergrenze, sind aber nie standardmäßig aktiv.
Jede braucht zusätzlich ihren `multi_bot`-Schalter (`merge_enabled`, `policy.draft_*`,
`policy.trigger_missing_ci`, `policy.open_fix_prs`, `policy.publish_reviews`, `policy.close_integrated_prs`); eine Berechtigung allein öffnet nichts.
Eine Aktion je Aufruf:

```bash
githubbot-core --config instanz.json act pr.merge --params '{"repo": "o/r", "number": 7, "sha": "<40-hex>"}'
githubbot-core --config instanz.json act pr.merge --params '…' --apply --expect-plan <plan_sha256>
```

Das Schließen integrierter PRs braucht zusätzlich `typed_actions.close_repositories`, eine Liste
exakter Namen im Format `owner/repo`. `pr.close` und `multi_bot.policy.close_integrated_prs`
aktivieren, `multi_bot.merge_account` setzen und zunächst die Vorschau ausführen:
`act pr.close --params '{"repo":"o/r","number":7,"sha":"<40-hex-head>","integration_sha":"<40-hex-aktueller-default>","reason":"integrated"}'`.
Nur den geprüften Plan mit `--expect-plan` anwenden. Auch Drafts und gestapelte PRs sind nur
dann geeignet, wenn ihr Head nachweislich in diesem Default-Branch-Commit enthalten ist.
Die Aktion löscht keine Branches, veröffentlicht keine Kommentare und schließt keine noch
nicht integrierten Heads. Konto, Repository, Head und Default-Branch werden unmittelbar vor
PATCH erneut geprüft, PR-Zustand und Head danach zurückgelesen. GitHubs
[Update-Endpunkt](https://docs.github.com/en/rest/pulls/pulls#update-a-pull-request) bietet keine
atomare Head-Bedingung: Ein erst nach dem Schreiben erkanntes Rennen bleibt ein unbestätigter
Fehler. Unklare Schreibversuche nie blind wiederholen; zuerst den aktuellen PR lesen.
Scope-Sperren und unabhängige Prüfung des Integrationsnachweises bleiben Operator-Aufgaben.

Formale Reviews brauchen ein ausdrückliches Instanz-Opt-in, beispielsweise
`{"permissions":{"enabled":["pr.review"]},"multi_bot":{"merge_account":"example-bot","policy":{"publish_reviews":true}}}`.
Danach `act pr.review --params '{"repo":"o/r","number":7,"sha":"<40-hex>","event":"COMMENT","body":"Prüfumfang und Belege"}'`
als Vorschau ausführen und genau diesen Plan anwenden. Anders als `issue.comment` entsteht ein
veröffentlichtes GitHub-Review. Ein fehlendes Event oder leerer Text wird verweigert;
Inline-Kommentare und ausstehende Reviews werden nicht unterstützt.
Die [GitHub-Review-API](https://docs.github.com/en/rest/pulls/reviews#create-a-review-for-a-pull-request)
bindet das Review an `commit_id`; Core liest den Head zusätzlich vor und nach Veröffentlichung.
Drafts erlauben nur `COMMENT`; gestapelte PRs dürfen geprüft werden, ohne Merge-Gates zu lockern.
Ein vorhandenes Review dieses Kontos am selben Head verhindert einen weiteren POST, auch nach
einem unklaren Timeout. Bei fehlgeschlagenem POST/Readback kann das Review bereits existieren:
vor einer Wiederholung die gemeldete Review-ID oder Liste prüfen. Gleichzeitige Publisher brauchen
weiter gemeinsame Scope-Locks; dies ist keine atomare Eindeutigkeitsgarantie des Servers.
Vollständige Diff-Prüfung, Unabhängigkeit der Autorensitzung, Scope-Locks und Belege bleiben
Aufgabe des Aufrufers. Approval/Änderungswünsche am eigenen Konto-PR werden verweigert; ein
anderes GitHub-Konto allein beweist jedoch keine unabhängige Sitzung. Die Installation aktiviert
die Fähigkeit nicht; bestehende Instanzkonfigurationen bleiben unverändert.

```json
{"permissions": {"enabled": ["issue.add_labels", "issue.comment", "api.request"],
                 "api_write_prefixes": ["user/starred/"]}}
```

## Ein Plugin schreiben (SPI v1)

Einen Entry Point in der Gruppe `githubbot_core.plugins` deklarieren, der auf eine Factory ohne
Argumente zeigt:

```toml
[project.entry-points."githubbot_core.plugins"]
my-extension = "my_extension:create"
```

```python
from githubbot_core.actions import Action
from githubbot_core.plugins import SPI_VERSION


class MyExtension:
    name = "my-extension"
    spi_version = SPI_VERSION

    def describe(self):
        return {"version": "1.0.0", "capabilities": ["plan"]}

    def plan(self, ctx):  # ctx.config, ctx.transport (nur lesend), ctx.args
        data, error = ctx.transport.get("repos/owner/repo")
        return [Action("api.request", {"method": "PUT", "endpoint": "user/starred/owner/repo"}, reason="example")]

    def pr_policy_checks(self, pr, files, diff):  # optional
        return [("no_large_binaries", True, "OK")]


def create():
    return MyExtension()
```

Plugins schreiben nie selbst: Der Kern zeigt ihren Plan als Vorschau oder führt ihn unter den
konfigurierten Rechten aus. Beim Planen erhalten sie nur einen lesenden Transport.

## Review-Gate

`githubbot-core gate-scaffold --dest <checkout> [--namespace name]` zeigt als Vorschau und schreibt
mit `--apply` die Dateien `.github/workflows/review-gate.yml` und den eigenständigen Prüfer
`.github/review-gate/review_gate.py` in ein Ziel-Repository. Belege werden mit
`githubbot-core review-gate create|sign|verify|dispatch` erzeugt, signiert, geprüft und übermittelt.
Details, Vertrauensgrenzen und Rollback: [docs/REVIEW_GATE.md](docs/REVIEW_GATE.md) (Englisch).

## Entwicklung

```bash
pip install -e ".[dev]"
python -m pytest            # Unit- und Vertragstests
ruff check .
ruff format --check .
GITHUBBOT_CORE_CONSUMER_TEST=1 python -m pytest tests/test_consumer_install.py   # Installationstest im frischen venv
```

## Herkunft

Geschrieben von Lukas Geiger mit KI-Unterstützung (Codeerzeugung und Review durch große
Sprachmodelle), aus einem privaten Pflegewerkzeug herausgelöst und als neuer Baum ohne dessen
Historie aufgebaut. Es ist kein Fremdcode enthalten; siehe
[THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md).

## Lizenz

[MIT](LICENSE)


## MULTI-BOT als optionale Agentenrolle

`python -m githubbot_core multi-bot` startet die paketierte Rolle über TASKPLAN. Das sichtbare Menü enthält **1 operator** (Standard), **2 bot-triage** (nur PR-Triage/Reviews) und **3 github-maintain** (Fixes und Pflege). Operator prüft vor jeder neuen Einheit frisch PRs, dann konkrete Fixes, dann Policies/Gates/Privacy und Care. Die 3a/3b-Heuristik bevorzugt anfangs Policies und wechselt nach belegten Abschlüssen; dringende Policies gehen vor normaler Care. Das Startcenter verwendet denselben CLI-Aufruf.
`--provider`, `--model`, `--effort` und `--mode` wählen ausdrücklich; die Provider-Ausführung
bleibt in TASKPLAN. Fehlt dieses optionale Modul, erscheint ein Installationshinweis und
kein Anbieter startet. `--dry-run` aktiviert TASKPLANs Trockenlauf ohne Sonde.

Wheel und sdist enthalten den deutschen Prompt, neutrale Windows-/POSIX-Starter und die
Care-/Probe-Helfer. Ressourcen: `githubbot_core/prompts/MULTI-BOT.de.md`,
`githubbot_core/starters/windows/MULTI-BOT.bat`, `starters/windows/providers/`,
`starters/posix/start-multi-bot.sh`. Auf POSIX funktioniert `sh start-multi-bot.sh` auch
bei verlorenem Ausführungsrecht. Systemprofil: `githubbot-core --json multi-bot-role --mode operator`
exportiert jeweils einen Rollen-Descriptor im bestehenden strikten Schema. Der bisherige
`system-agent`-Descriptor bleibt unverändert; die drei Rollen stehen separat in der
Paketresource `multibot_roles.json`.

Standardmäßig ist der Betriebsroot das aktuelle Verzeichnis, Merge deaktiviert und
Vollzugriff nicht erzwungen. Explizite private Konfiguration: `multi_bot.root`,
`instance_prompt`, `merge_account`, `merge_enabled`, optional `trusted_automation` in
`--config DATEI`; `MULTIBOT_ROOT`/`MULTIBOT_INSTANCE_PROMPT` sind entsprechende Overrides.
Der Starter lädt keine Tokens aus einem festen Credential-Ordner. Konten, Auth, Slots und
Hostpfade gehören in die Instanz, niemals in die neutrale Vorlage. Core-Permissions können
weiterhin nur eingeschränkt werden; der Rollenprompt erweitert die Aktionsrechte nicht.

`githubbot-core multi-bot-care --root PFAD next` und `multi-bot-probe --root PFAD` lesen
explizite Instanzdaten (`config/repo_registry.json`, `config/orgs.json`, Hostlogs). Ohne
Daten melden sie HOLD. Claims ersetzen keine Projektsperren; keine ausführbare Merge-Automatik
oder neue Hintergrundroutine wird installiert. Private Extensions und private Runtime
bleiben eigenständige, getrennte Konsumenten.

Die alten benannten Flags `triage`, `review-merge`, `aftercare` bleiben mit ihrem bisherigen begrenzten Umfang verfügbar, erscheinen aber nicht im neuen Dreiermenü. Eine Rollenwahl aktiviert keine Merges und erweitert keine Permission-Decke.

`githubbot-core --json multi-bot-select --input SNAPSHOT.json --mode operator` wählt deterministisch und ausschließlich lesend aus vorhandenen Kandidaten. Keine Queue, Auftragsanlage, Persistierung oder Agentenstarts. Der Snapshot enthält `candidates`, optional `processed` und `lastMaintenance`: Kandidaten brauchen `id`, exakte 40-stellige lowercase Commit-`revision`, `status` (`ready`, `blocked`, `done`), `category` (`prs`, `fixes`, `policies`, `care`) und optional `urgent` (bool). Ein `processed`-Eintrag bindet dieselben Felder an `blocked`/`done` und eine nichtleere `evidence`-Referenz; die tatsächliche Belegprüfung liegt beim Aufrufer. `lastMaintenance` ist ein `{id, revision}`-Verweis auf einen solchen erfolgreichen Policies-/Care-Abschluss. Auswahl und zwei leere Prüfungen verändern nichts. Unbekannte Werte werden abgewiesen. Neue PR-Heads kommen wieder vor Fixes/Pflege; erledigte oder blockierte gleiche Heads bleiben übersprungen, bis der zuständige Workflow neue Belege liefert. Gleichrangige Kandidaten werden nach ID und SHA sortiert.

Der öffentliche ASCII-Windows-Starter trägt den Titel MULTI-BOT COMPANION, zeigt den Vordergrundbetrieb und wartet nach Erfolg, Fehler oder STOP auf eine Taste. Ausnahmen: explizites `--dry-run`, `TASKPLAN_STARTER_DRY_RUN=1` oder `MULTIBOT_NO_PAUSE=1`. Er installiert nichts und öffnet kein zusätzliches Fenster.

## Hostlokale Request-Koordination

Angewendete Aktionen verwenden jetzt dauerhafte lokale Inflight-/Unknown-Journale
und OS-Sperren, auch ohne optionale Receipt-Datei. Bekannte Rate-Limits führen zu
persistentem HOLD; Schreibaktionen werden niemals automatisch wiederholt. Exakte
Review-/Merge-Leseprüfungen können unbekannte Ergebnisse bestätigen; andere bleiben
gesperrt. Die Garantie gilt für kooperierende Prozesse mit gemeinsamem lokalem
Zustand, nicht für mehrere Hosts. Einzelheiten und Wiederaufnahmegrenzen stehen
im [Koordinationsvertrag](docs/TRANSPORT_COORDINATION.md).


Nur eine finale HTTP-2xx-Antwort kann einen erfolgreichen Transportaufruf abschließen. Eine isolierte 1xx-/3xx-Antwort erhält auch bei CLI-Exitcode null den Unsicherheitsmarker und sperrt Folgeanfragen. Der Core folgt keinem Redirect und wiederholt keinen Request. Die Redirect-Verarbeitung liegt bei GitHub CLI; dessen `--include` gibt die finale Antwort aus. Eindeutige Client-Ablehnungen und Rate-/Policy-HOLDs bleiben getrennt behandelt; 5xx, Zeitüberschreitungen und mehrdeutige Ausgänge bleiben gesperrt. Eine 2xx-Transportantwort ersetzt keine aktionsspezifische Ergebnisprüfung.
