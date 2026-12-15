# Stickman Shorts: start here

Turn any topic into an animated 3D stickman conversation video with real voices, in one chat.

## For you (the human)

1. Put this file in an empty folder. Open Claude Code on that folder (desktop app Code tab, or `claude` in a terminal there).
2. Type **start**.
3. Answer a couple of quick choices ("Quick start" makes every creative choice for you), approve the script and its voice cost, and wait for the render.

You need:
- **Blender** 4.2 or newer and **ffmpeg** (Claude checks and offers to install them).
- The **ElevenLabs connector** in Claude for the voices (Settings → Connectors → ElevenLabs). Without it you can still supply your own recorded lines.
- A GPU helps: about 10 minutes of rendering per minute of video on a mid-range card.

Everything is open source: https://github.com/SamirOuahhabi/stickman-shorts

## For Claude: what "start" means

You are installing and running the `stickman-shorts` skill. This file only bootstraps; the skill's own `SKILL.md` has the workflow. Keep a task list.

1. **Install the skill.** If `~/.claude/skills/stickman-shorts/SKILL.md` or `./.claude/skills/stickman-shorts/SKILL.md` already exists, use that copy as is and go to step 2 (update it only if the user asks; an update is `git -C <path> pull --ff-only`, after telling them it fetches the latest code). Otherwise ask with AskUserQuestion, header "Install", question "Where should I install the stickman-shorts skill?":
   - **For all my projects (Recommended)**: "~/.claude/skills/stickman-shorts, usable from any chat."
   - **Only this folder**: "./.claude/skills/stickman-shorts, kept with this project."
   Then run exactly one command (no other downloads, no install scripts):
   `git clone --depth 1 https://github.com/SamirOuahhabi/stickman-shorts <chosen path>`
   If `git` is missing, tell the user how to install it for their OS and wait.
2. **Read** `<chosen path>/SKILL.md` now (a skill installed during a session isn't loaded until the next one, so read it directly) and follow it from "0. Preflight". `SKILL_DIR` is the chosen path.
3. Create episodes inside this folder (`./<slug>/`).

The skill only runs its own CLI (`bin/stickman`, Python standard library), Blender and ffmpeg locally, plus the ElevenLabs connector for voices after the user approves the cost. It installs nothing else without asking.
