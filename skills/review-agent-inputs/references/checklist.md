# Controls to look for

## Reading

- Tool results go back in `tool_result` blocks, never pasted into the system prompt.
- Text shown to a person before approval is the same text the model saw. Watch for HTML comments,
  hidden elements, zero-width characters and Unicode tag characters.
- Names and descriptions are outside text too: file names, subject lines, column names, and the tool
  descriptions of third-party MCP servers.

## Acting

| Call | Enforced by code | Does not count |
| --- | --- | --- |
| Database | Read-only connection or role, row limit, timeout | A regex that looks for `DELETE` |
| Shell | Fixed command with an argument list | Quoting a string the model wrote |
| Files | Resolved path checked against one folder | Rejecting names that contain `..` |
| HTTP | Allowlist of hosts, checked again after redirects | Blocking `localhost` by name |
| Email, chat | Allowlist, or approval that shows recipient and full text | "Only email customers" in a prompt |
| Payments, deletion | Approval for each action | Approval once per session |

## Quiet ways out

- Markdown images and links: rendering `![](https://host/?q=...)` sends a request without a click.
- Error messages and logs that repeat private data to someone else.
- Memory or notes that a later conversation reads back as trusted.
- A search or fetch tool whose query can carry data out.

## Limits

- A cap on steps, tokens and spending per conversation.
- Credentials scoped to the user the agent is acting for, not one shared admin key.
- A log of tool calls with their arguments, so an incident can be reconstructed.
