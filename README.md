# screenrecording-personalisiert

Ein Skill für Claude Code. Er erstellt aus einer einzigen Bildschirmaufnahme beliebig viele
personalisierte Videos, eines je Empfänger. Gesicht und Stimme werden dafür nicht neu aufgenommen.

## Aufbau eines Videos

Jedes Video besteht aus drei Teilen:

1. **Intro:** Der Sprecher als Avatar, bildschirmfüllend, mit einer individuell erstellten Nachricht.
2. **Hauptteil:** Ein Produkt oder eine Dienstleistung wird erklärt, angepasst an den jeweiligen Empfänger.
3. **Outro:** Der Sprecher ist wieder groß im Bild, mit einer individuell erstellten Nachricht.

Was in den einzelnen Teilen gesagt wird, bestimmt jeder selbst. Dafür gibt es einmal pro Aufnahme einen Grundtext, den du selbst schreibst, aus Stichpunkten machen lässt oder ganz der KI überlässt. Für jeden Empfänger werden dann nur die markierten Stellen angepasst.

## Was einmal vorbereitet wird

- Eine Bildschirmaufnahme, so wie man sie selbst haben möchte. Sie dient für alle Empfänger.
- Eine geklonte Stimme bei ElevenLabs (Voice-ID).
- Ein Avatar bei HeyGen (ID des Looks).

## Was pro Empfänger passiert

1. Eine Datei mit den Angaben zum Empfänger, Inhalt frei wählbar.
2. Claude schreibt daraus den Sprechertext für alle drei Teile und zeigt ihn.
3. ElevenLabs spricht den Text mit der geklonten Stimme.
4. HeyGen erstellt Intro und Outro mit dem Avatar.
5. Claude schneidet die Bildschirmaufnahme passend zur Stimme und setzt alles zu einem Video zusammen.

Jeder Schritt wird gezeigt und freigegeben. Vor jedem Schritt, der Guthaben bei ElevenLabs oder
HeyGen kostet, nennt Claude den ungefähren Preis und wartet auf ein Ja.

## Voraussetzungen

- Claude Code mit verbundenen Konnektoren für **ElevenLabs** und **HeyGen** (API-Schlüssel braucht
  der Skill nicht)
- `ffmpeg` und Python 3
- Ein Konto mit Guthaben bei **ElevenLabs** und bei **HeyGen**. Die eingestellte Avatar-Engine
  (Avatar 6 Pro) gibt es bei HeyGen ab dem Pro-Plan; Avatar 6 Turbo läuft ab dem Creator-Plan und lässt
  sich in `config.json → avatar.engine` einstellen (`heygen-avatar-6-turbo`).
- Optional `whisper-cli` mit dem Modell `ggml-large-v3`, damit Klicks genau auf die passenden Wörter
  fallen

## Installation

```bash
git clone https://github.com/AiBoris/screenrecording-personalisiert.git ~/.claude/skills/screenrecording-personalisiert
```

Danach steht der Skill in Claude Code als `/screenrecording-personalisiert` bereit.

## Ablauf

| Eingabe | Ergebnis |
|---|---|
| `/screenrecording-personalisiert neu <projekt>` | legt ein Projekt an (ein Projekt je Bildschirmaufnahme) |
| `/screenrecording-personalisiert setup` | prüft, was noch fehlt: Name, Voice-ID, Avatar-ID, Aufnahme |
| `/screenrecording-personalisiert aufnahme` | teilt die Aufnahme in Abschnitte ein |
| `/screenrecording-personalisiert grundtext` | legt einmal pro Aufnahme den Grundtext fest: selbst geschrieben, aus Stichpunkten oder von der KI. Je Empfänger ändern sich nur die markierten Stellen |
| `/screenrecording-personalisiert recherche <empfänger> <url>` | liest die Webseite des Empfängers, schreibt die Empfänger-Datei mit Quellen und macht einen Webseiten-Abschnitt fürs Video |
| `/screenrecording-personalisiert <empfänger>` | erstellt das Video für einen Empfänger aus `leads/<empfänger>.md` |
| `/screenrecording-personalisiert liste <datei>` | viele Empfänger aus einer Liste: alle Skripte in einer Übersicht, eine Kostenfrage für alle |
| `/screenrecording-personalisiert uebersicht` | Stand aller Empfänger und was die offenen Schritte kosten |

Das fertige Video liegt in `out/<empfänger>/final.mp4`, dazu ein Vorschaubild (`thumbnail.jpg`) und ein GIF für E-Mails (`preview.gif`). Auf Wunsch kommen Untertitel dazu, als Datei (`untertitel.vtt`) oder fest ins Bild geschrieben.

Gibt es mehrere Projekte, etwa eine Aufnahme pro Branche, wählt der Skill das passende über `branchen` in der `config.json`. Das Verschicken gehört nicht zum Skill.

## Aufbau

- `SKILL.md`: Ablauf und Regeln für Claude
- `template/`: Gerüst für ein neues Projekt (Einstellungen, Vorlagen, lokale Skripte für Schnitt
  und Zusammenbau)

Die Skripte laufen lokal und rufen selbst keinen kostenpflichtigen Dienst auf.

## Brauchst du Unterstützung?

Im [Videoselling Club](https://askboristomasi.com/skool-de) gibt es:

- 1:1-Support bei der Einrichtung
- weitere Skills und Tipps
- einen Done-for-You-Service

Der Skill weist im Chat einmal pro Projekt auf dieses Angebot hin: wenn die Einrichtung hakt oder nach dem ersten fertigen Video. Danach nicht mehr.
