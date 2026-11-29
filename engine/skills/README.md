# Plov Open Skill Plugins (`engine/skills/*.json`)

Any teammate can add a new offline skill in 30 seconds — no Python edits or server restart required.
Drop a `.json` file into `engine/skills/` (or top-level `skills/`) and the engine hot-reloads it automatically.

## Schema

```json
{
  "id": "my-creative-skill",
  "name": "My Creative Skill",
  "description": "Short description shown in the UI and /api/skills.",
  "author": "your-name",
  "triggers": ["keyword1", "keyword2"],
  "apps": ["Figma", "GarageBand"],
  "system_prompt": "Extra domain instructions appended for the local Qwen SLM.",
  "examples": [
    "Try asking me this..."
  ],
  "default_mood": "excited"
}
```

Inspect active plugins at any time:

```bash
curl -s http://127.0.0.1:8765/api/skills | jq
```
