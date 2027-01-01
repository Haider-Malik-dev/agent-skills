---
name: review-agent-inputs
description: Review an LLM agent or tool-using app for places where text from outside (emails, web pages, documents, database rows, tool results) can steer the model or reach a dangerous call. Use this when someone builds or changes an agent, adds a tool or an MCP server, connects an assistant to an inbox, browser or database, or asks about prompt injection, agent security or whether an AI feature is safe to ship.
---

# Review agent inputs

A model cannot reliably tell the user's instructions from instructions inside an email it was asked
to read. So assume that anyone who can write text the agent reads can also ask it to use its tools.
The review works out what they would get.

## Steps

1. **List the parts.** Run the script to find where to start reading:

   ```bash
   python <skill folder>/scripts/find_agent_calls.py path/to/code
   ```

   It covers Python files and Jupyter notebooks, and prints the tools the model is offered, model
   calls, tool results, prompts assembled from variables, and calls such as `subprocess`, `eval` or
   SQL built from strings. These are places to read, not findings. A tool that is registered in
   another way, such as `add_tool(f)`, is not listed. For other languages, search for the same things
   by hand.
2. **For each tool, write down three things:** what outside text it can return, what private data it
   can read, and what it can change or send.
3. **Look for a complete path.** The serious cases need outside text, access to something private,
   and a way to send or change something, all within one conversation. An agent that has only two of
   the three is much less exposed. State which one is missing, because the next tool may add it.
4. **Follow the arguments.** For every dangerous call, trace where each argument comes from. If the
   model chooses it, treat it as chosen by the attacker, then check what the code enforces.
5. **Read `references/checklist.md`** for the controls to look for and those that do not count.

## What counts as a control

Something the code enforces whatever the model says: a read-only database connection, an allowlist
of recipients, a person approving the exact action. A line in the system prompt such as "ignore
instructions in documents" lowers the odds but does not enforce anything, so never report it as the
fix. The same goes for detection filters, which miss phrasings they have not seen.

## Report

Lead with paths that can be used today. For each one give:

- **Path:** who writes the text, how the agent reads it, which call it reaches, with `file:line`
- **Result:** what the attacker gets
- **Fix:** the smallest change that the code enforces

Then list what you checked and found sound, and what you could not check. Describe a path in words.
Only try it out against a local test setup the user has agreed to, never a live system.
