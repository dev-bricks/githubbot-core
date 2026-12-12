# Changelog / Änderungsprotokoll

Alle wesentlichen Änderungen an diesem Projekt werden hier dokumentiert.
All notable changes to this project are documented here.
Format: [Keep a Changelog](https://keepachangelog.com/de/1.1.0/), [Semantic Versioning](https://semver.org/).

## [Unreleased]

### Hinzugefügt / Added

- `pr.close`: zweiter Integrationsbeweis per Inhaltsgleichheit für Squash- und Neuschreib-Merges. Scheitert der Commit-Beweis (Head im Verlauf des
  gebundenen Default-Commits), prüft die Aktion, ob jede vom Pull Request berührte Datei am gepinnten Default-Commit exakt Blob-SHA und Modus des Heads hat
  (gelöschte Dateien dürfen dort und im Head fehlen, umbenannte nicht mehr unter dem alten Pfad liegen). Voraussetzungen, fail-closed bei jedem Zweifel:
  vollständige Dateiliste (Anzahl gleich `changed_files`, unter dem 3000er-Limit, paginiert gelesen), beide Bäume rekursiv und nicht abgeschnitten, keine
  doppelten Pfade, Blob-SHA der Dateiliste gleich dem Blob im Head-Baum. Ein fehlgeschlagener Vergleichsaufruf wird nicht durch den Inhaltsbeweis ersetzt.
  Der Beleg steht im Receipt (`proof: content`, `proved_files`). / `pr.close`: second integration proof by content equality for squash and rewritten
  merges (see the German text); the receipt names the proof.

### Geändert / Changed

- STOPP-Gate, Zeilenanfang erweitert: Vor einem großgeschriebenen `STOP`/`HOLD` am Zeilenanfang darf jetzt beliebige Dekoration aus Nicht-Buchstaben und Nicht-Ziffern stehen
  (Emoji wie `🛑 HOLD`, `⛔ STOP: CI rot`, Gedankenstriche, `!!!`, `->`), höchstens ein Aufzählungszeichen (`1.`, `12)`, `a)`) und höchstens ein Aufgabenkästchen (`- [x] STOP`).
  Kein Stopp bleiben Marker nach Anführungszeichen, `(`, Backtick, `~` und `>` (Zitat) sowie HTML (`<b>STOP</b>`), außerdem `ab) STOP`, `Ergebnis: STOP`, `STOPPED`, `STOP.MULTI-BOT`.
  Gegenüber dem Stand nach der Lockerung wird nichts lockerer. / Stop gate, line start widened: a capitalised `STOP`/`HOLD` at the start of a line may now follow any run of
  non-alphanumeric decoration (emoji such as `🛑 HOLD`, dashes, `!!!`, `->`), at most one enumerator (`1.`, `12)`, `a)`) and at most one task box (`- [x] STOP`). A marker after quotation
  marks, `(`, a backtick, `~` or `>` (quote), HTML (`<b>STOP</b>`), `ab) STOP`, `Ergebnis: STOP`, `STOPPED` and `STOP.MULTI-BOT` still do not count. Nothing becomes looser than before.
- STOPP-Gate, Entscheidung des Eigentümers vom 12.12.2026 („etwas lockern“): Zwei Arten von Fließtext lösen kein Stoppsignal mehr aus: ein Bindestrich-Kompositum
  mit „Stopp“ als hinterem Teil (`Prozess-Stopp`, `Not-Stopp`; `Merge-Stopp` und `Mergestopp` sind Merge-Anweisungen und bleiben Treffer) und ein großgeschriebenes `STOP` oder `HOLD` mitten in der Zeile
  (`Please HOLD this`, `Ergebnis: STOP`). `STOP` und `HOLD` (nur Großbuchstaben) gelten weiter, wenn die Zeile damit beginnt, auch nach Listen-, Überschriften-, Hervorhebungs-
  oder Klammerzeichen und mit jedem Trennzeichen oder Text danach (`HOLD this until Monday`, `- STOP: Grund`, `STOP – Grund`, `**STOP** CI rot`); `STOPPED`, `STOP_FILE` und
  Dateinamen wie `STOP.MULTI-BOT` zählen nicht; `STOP` ist als Zeilenanfang neu. Unverändert: „Stopp“ als eigenes Wort (auch `Stopp-Gate`), „nicht mergen“, „do not merge“,
  „don't merge“, Negationen, Marker-Zeilen, CHANGES_REQUESTED-Reviews, Zitat- und Codeblock-Behandlung, fail-closed bei Lesefehlern. / Stop gate, owner decision of
  2026-12-12: a hyphenated compound ending in `-Stopp` (except `Merge-Stopp`/`Mergestopp`, which stay signals) and a capitalised `STOP`/`HOLD` in the middle of a line no longer count as a stop signal;
  `STOP`/`HOLD` (capitals only) still count when the line starts with it, also after list, heading, emphasis or bracket marks and followed by any separator or text
  (`HOLD this until Monday`, `- STOP: reason`, `STOP – reason`, `**STOP** CI red`); `STOPPED`, `STOP_FILE` and file names such as `STOP.MULTI-BOT` do not, and `STOP` is new at the line start.
  Unchanged: the word `Stopp`, `nicht mergen`/`do not merge`/`don't merge`, negations, marker lines, CHANGES_REQUESTED reviews, quote and code-block handling.

## [0.3.0] - 2026-11-30

### Geändert / Changed

- Transport-Koordination, Marker-Schema: Die Marker-Datei `github-com-request.json` trägt zwei neue optionale Felder, `read` (ein unbestätigter Lesezugriff, wird nach 60 s Abkühlung selbst aufgelöst) und `action` (Schlüssel des Aktionsjournals, an das ein Schreibzugriff vor dem Effekt gebunden wurde). **Ältere Versionen werten Marker mit diesen Feldern als ungültig und gehen fail-closed in HOLD; deshalb alle Runtimes, die dasselbe Koordinationsverzeichnis nutzen, eines Hosts gemeinsam auf 0.3.0 umstellen.** Marker ohne `read`/`action` (auch Altmarker) bleiben operator HOLD und lösen sich nicht selbst auf / the request marker gains two optional fields, `read` and `action`; older versions treat such a marker as invalid and fail closed into HOLD, so upgrade every runtime sharing one coordination directory on a host together; markers without them stay operator HOLD (T-20261130-823189295).

### Tests

- Das Aktionsjournal blockiert nach Ablauf der Abkühlung weiter für alle journalgebundenen Kinds (`issue.comment`, `issue.add_labels`, `actions.dispatch`, `actions.rerun`, `pr.create`, `pr.review`, `pr.close`, `git.push_branch`), nicht nur für `pr.merge`; `test_timeout_and_restart_keep_request_marker_without_retry` heißt jetzt `test_timeout_settles_read_marker_into_cooldown_and_restart_sends_nothing` / the action journal keeps blocking after the cooldown for every journal-bound kind, not only `pr.merge`; one test renamed to match its behaviour (#24 follow-up).

### Behoben / Fixed

- Transport-Koordination: Ein unbestätigter Lesezugriff (GET) hinterlässt keinen dauerhaften host-weiten Unsicherheitsmarker mehr, sondern eine 60-Sekunden-Abkühlung; ebenso ein an das Aktionsjournal gebundener Schreibzugriff, dessen Wirkungsunsicherheit im Journal bleibt, bis der Ziel-Readback sie auflöst (Merge: eingetreten oder ausgeblieben). Ungebundene Schreibzugriffe und Marker älterer Versionen bleiben im HOLD. Ein Transportfehler beim Identitätsabruf (`pr.merge`, `pr.review`, `pr.close`, `git.push_branch`) wird nicht mehr als falsche Identität gemeldet. Der Merge-Readback nutzt bei fehlendem `merge_commit_sha` (REST 2026-03-10) die GraphQL-Leseabfrage / an unconfirmed GET now settles into a 60 s cooldown instead of a permanent host-wide uncertainty HOLD, as does a journal-bound write whose effect uncertainty stays in the action journal until the target readback resolves it; identity transport failures get their own error text (T-20261130-841353723).

- `actions.rerun`: Sicherheitsabstand von einer Stunde vor der 30-Tage-Grenze (`_RERUN_WINDOW`), damit Uhrabweichung oder ein genau 30 Tage alter Lauf den POST nicht doch absetzen und einen 403 mit host-weitem policy HOLD ausloesen / one-hour safety margin before the 30-day re-run limit (Folgepunkt zu #21, T-20261127-325831929).

- `actions.rerun`: Ein Lauf außerhalb des 30-Tage-Rerun-Fensters von GitHub wird lokal abgelehnt, ohne den POST zu senden. Der sonst folgende HTTP 403 setzte einen persistenten host-weiten `policy_hold` und blockierte alle koordinierten Schreibaktionen / a run older than 30 days is refused locally without sending the POST; its 403 used to set a persistent host-wide policy HOLD. Jeder andere 403 bleibt unverändert fail-closed (Ticket T-20261127-325831929).

## [0.2.2] - 2026-11-22

### Behoben / Fixed

- STOPP-Gate: Eine Freigabeformel in einem eingerückten Codeblock (Tab oder vier Leerzeichen)
  hebt nicht mehr auf, gleich behandelt wie Fences und Zitate / an indented code block line
  never counts as a release.
- STOPP-Gate: Schreibt der Bot unter einem Owner-Konto (`multi_bot.owner_fallback: true` oder
  `merge_account` in `policy.stop_release_accounts`), verweigern `issue.comment`, `pr.review` und
  `api.request` auf Kommentar-/Review-Endpunkte jeden Text mit Freigabezeile. So hebt der Bot im
  Owner-Fallback keinen STOPP selbst auf / under an owner account the bot never posts a release
  line. Labels mit Auto-Merge-Wirkung wurden geprüft: Kein Workflow der betreuten Organisationen
  merged auf ein Label, daher keine Label-Sperre / no label-driven auto-merge workflow exists.

### Hinzugefügt / Added

- STOPP-Gate für `pr.merge` und `pr.review` mit `APPROVE` (#18): Ein STOPP-, „NICHT MERGEN“-,
  „do not merge“- oder `REQUEST_CHANGES`-Signal in PR-Kommentaren, Inline-Review-Kommentaren
  oder Reviews hält Approve und Merge an, unabhängig vom Konto. Aufheben kann es nur eine spätere
  eigene Zeile `STOPP aufgehoben` (o. ä.) desselben Kontos oder eines Kontos aus
  `policy.stop_release_accounts`, oder ein späteres Approve desselben Kontos auf einem per
  Compare nachweislich neueren Head; das Merge-Konto hebt nie durch Approve auf. Unlesbare
  Daten gelten als HOLD; scharfes Auto-Merge wird im HOLD gemeldet. / Stop-signal gate on
  approve and merge, account-independent, strict line-anchored release, fail closed.
- Opt-in-Aktion `pr.close` für nachweislich integrierte Heads: explizite Repository-Liste,
  eigenes Policy-Opt-in, exakte Head-/Default-SHAs, Kontoprüfung und unabhängiges Rücklesen.
  Keine Branch-Löschung, keine pauschalen Schließungen. / Typed opt-in closure of heads
  proven contained in the pinned default branch, with explicit repository scope and readback.
- Opt-in-Aktion `pr.review` für formale GitHub-Reviews am exakten Head mit Kontoprüfung,
  verpflichtendem Event/Text, Duplikatprüfung und unabhängigem Review-/Head-Readback.
  Standardmäßig deaktiviert; braucht `permissions.enabled` und `policy.publish_reviews`.
  Keine automatische Aktivierung oder Abnahme eigener Änderungen. / Opt-in formal reviews
  bound to the exact commit, with account checks, duplicate detection and independent readback.
- Getypte Schreibaktionen `pr.merge`, `pr.ready`, `actions.dispatch`, `actions.rerun`, `pr.create`
  und `git.push_branch` mit frischem Lesen, exakter Head-Bindung und Rücklesen; in der
  Standard-Obergrenze, aber nie standardmäßig aktiv. Jede braucht zusätzlich ihren
  `multi_bot`-Schalter. Neues Kommando `act` (Vorschau, dann `--apply --expect-plan`). Der
  MULTI-BOT-Laufvertrag nennt `effective_enabled`. / Typed write actions with fresh re-read,
  exact head binding and readback; in the default ceiling, never enabled by default, each gated
  by its `multi_bot` switch. New `act` command; the run contract reports `effective_enabled`.
- Prompt und Rollen-JSON mit festem LF (`.gitattributes`), damit der Policy-Hash nicht vom
  Checkout abhängt / prompt and role JSON pinned to LF so the policy hash is checkout-independent.
- Ship neutral MULTI-BOT Windows/POSIX starters, German prompt and runtime helpers in wheel/sdist.
- Export separate MULTI-BOT role descriptors using the strict existing schema; preserve system-agent unchanged.
- Delegate optional provider launching to TASKPLAN; missing dependency fails closed with an install hint.
- Keep roots, accounts, authentication and full-access settings in explicit private instance configuration.

### Geändert / Changed

- Gesamter Baum mit `ruff format` formatiert (keine Codeänderung, AST identisch); CI prüft jetzt
  zusätzlich `ruff format --check` / whole tree formatted with `ruff format` (no code change, AST
  identical); CI now also runs `ruff format --check`.
- README (EN/DE) mit Banner (`assets/banner.png`, Quelle `assets/banner.svg`); Testkommentar
  neutral formuliert / README banner added; a test comment worded neutrally.

## [0.2.1] - 2026-10-11

### Geändert / Changed

- `system-agent`: `sha256` bezieht sich auf schema+id+blueprint und ist für Konsumenten nachrechenbar /
  sha256 scope: schema+id+blueprint, verifiable by consumers (canonical JSON, sorted keys, compact
  separators, UTF-8, `ensure_ascii=False`; excludes version, capability, permissions, `_meta`).
  The hash value of the unchanged v0.2.0 blueprint changes from the old whole-file hash.

## [0.2.0] - 2026-10-11

### Hinzugefügt / Added

- Befehl `system-agent`: versionierte, gehashte Systemagent-Vorlage (`githubbot-core.system-agent/v1`)
  mit Agent-Studio-Blueprint-Feldern, nur bei installiertem Paket vorhanden /
  `system-agent` command: versioned, hashed system agent template with agent-studio blueprint fields,
  present only where the package is installed.

## [0.1.0] - 2026-10-11

### Hinzugefügt / Added

- Installierbares Paket `githubbot-core` mit CLI `githubbot-core` und JSON-Ergebnishülle
  `githubbot-core.result/v1` / installable package with CLI and JSON result envelope.
- Issue-Triage, Duplikaterkennung, PR-Zusammenfassung, Health-/Traffic-/Sterne-Berichte /
  issue triage, duplicate detection, PR summary, health/traffic/star reports.
- Vorschau/Ausführen-Vertrag mit Rechteobergrenze, Belegen und Idempotenz /
  preview/apply contract with permission ceiling, receipts and idempotency.
- Geschichtete Konfiguration, Obergrenzen nur einengbar / layered configuration, ceilings narrow-only.
- Plugin-SPI v1 (Entry-Point-Gruppe `githubbot_core.plugins`) / plugin SPI v1.
- Credential-Adapter (Umgebung, `gh auth token`) mit Schwärzung / credential adapter with redaction.
- Namensraumunabhängiges Exact-SHA-Review-Gate samt Workflow-Scaffold /
  namespace-independent exact-SHA review gate with workflow scaffold.
