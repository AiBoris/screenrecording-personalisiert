# Projekt: personalisierte Screenrecording-Videos

Dieses Projekt gehört zum Skill `screenrecording-personalisiert`
(`~/.claude/skills/screenrecording-personalisiert/SKILL.md`). Dort stehen Ablauf und Textregeln.

Drei Regeln gelten immer:

1. **Keine Credits ohne Ja.** Stimme (ElevenLabs-Verbindung) und Avatar-Clips (HeyGen-Verbindung) kosten
   Credits. Erst die kostenlose Liste zeigen (`voice.py <lead>`, `avatar_clip.py <lead>`), Umfang und Kosten
   nennen, auf das Ja zu genau diesem Lauf warten. Die Skripte selbst rufen keinen der Dienste auf.
2. **Skript zuerst zeigen.** Vor jeder Generierung `.venv/bin/python pipeline/lead.py <lead>` zeigen und freigeben lassen.
3. **Die Aufnahme in `aufnahme/` wird nur gelesen**, nie geschnitten, umbenannt oder überschrieben.
   API-Schlüssel braucht das Projekt nicht.
