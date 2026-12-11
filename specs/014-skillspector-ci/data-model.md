# Data Model: SkillSpector CI Security Check

This feature adds no persistent domain entities or database changes. SkillSpector's JSON report is ephemeral CI output in a temporary directory; the report summarizer reads it and emits a concise CI summary without modifying it.
