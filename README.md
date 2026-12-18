# Useful Agentic Coding Skills for 2027

## Superlinear Builder Review

How well do you work with coding agents? Ask your agent to review your decisions across a real project, show you what worked and suggest one change to try next.

### Try it in your project

Open a project conversation with substantial history, or a branch that keeps that history. Paste this prompt into your coding agent.

```text
Use the Superlinear Builder Review skill at
https://raw.githubusercontent.com/christinetyip/useful-agentic-coding-skills-for-2027/main/skills/superlinear-review/SKILL.md

Review how I worked with you across all available chats and the codebase for this project. Rate each of the five pillars, cite concrete examples, and recommend relevant Superlinear episodes. Tell me what you couldn't access. End with one improvement I can try in my next session. Keep the review read-only and return it here.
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

What the agent can review depends on the conversation history and project files it can access. You can provide selected project exports if earlier chats are missing. The optional [Python reader](skills/superlinear-review/scripts/project_chats.py) supports selected Codex and Claude Code JSONL formats. See the [usage instructions](skills/superlinear-review/SKILL.md#optional-jsonl-reader).

The reader runs locally and makes no network calls. Your agent may send text to its model provider. Only use project material you have permission to share with that agent. Keep your conversations, source code and private review out of public issues and pull requests.
