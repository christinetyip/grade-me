# Useful Agentic Coding Skills for 2027

## Superlinear Builder Review

How well do you work with coding agents? Ask your agent to review your decisions across a real project, show you what worked and suggest one change to try next.

### Try it in your project

Open a project conversation with substantial history, or a branch that keeps that history. Paste this prompt into your coding agent.

```text
Use the Superlinear Builder Review skill at
https://raw.githubusercontent.com/christinetyip/useful-agentic-coding-skills-for-2027/main/skills/superlinear-review/SKILL.md

Review how I worked with you across all available project chats (including T3 Code and connected environments, Codex, Claude Code, Gemini CLI, Antigravity or other local session histories) and the codebase for this project. Lead with a summary, quick episode recommendations and one copyable improvement to try in my next session, then break down coverage, the five pillars and concrete examples. Tell me what you couldn't access. Keep the review read-only and return it here.
```

If your agent can't open URLs, attach [SKILL.md](skills/superlinear-review/SKILL.md) directly. The file includes the complete rubric and a learning guide covering 22 [Superlinear episodes](https://www.youtube.com/@Superlinear_fm/videos).

### What the five pillars measure

| Pillar | Question |
|---|---|
| Intent specification | How clearly do you communicate what you want? |
| Agent orchestration | How do you choose tools, delegate and coordinate work? |
| Guardrails | Which mistakes do you prevent while leaving the agent room to work? |
| Verification | How do you know the result actually works? |
| Compounding | Which lessons make the next task easier? |

Your agent rates each pillar from 1 to 5 when there is enough evidence. It reports uncertainty and gaps separately. The ratings describe your work on this project. They aren't rankings against other builders.

### Project history and privacy

What the agent can review depends on the conversation history and project files it can access. The skill searches project-scoped history across T3 Code (including connected environments), Codex, Claude Code, Gemini CLI, Antigravity and any user-supplied exports. The optional [Python reader](skills/superlinear-review/scripts/project_chats.py) indexes local project sessions across those tools without leaving your machine. See the [usage instructions](skills/superlinear-review/SKILL.md#optional-local-history-reader).

The reader runs locally and makes no network calls. Your agent may send text to its model provider. Only use project material you have permission to share with that agent. Keep your conversations, source code and private review out of public issues and pull requests.
