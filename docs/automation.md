# Optional automation

The plugin registers two Claude Code hooks. Both exit immediately unless the plugin option **Automatic baseline and reminder** (`automation`) is on. It is off by default. Turn it on in `/config`, in the plugin's options under `/plugin`, or when installing:

```bash
claude plugin install proveit@proveit --config automation=true
```

| Event | What happens |
| --- | --- |
| `UserPromptSubmit` | At the first request of a session that is not a slash command, a baseline of the current repository is recorded, with the redacted text of the request |
| `Stop` | Completion claims in Claude's last message, such as "all tests pass", are kept (redacted, without the rest of the message) for the next verification. If files changed since that baseline, you see one message suggesting `/proveit:verify`. One per session |

The reminder is a message for you. It is not added to Claude's context, never blocks Claude from stopping and never starts a verification, so it cannot loop or use tokens. If a hook has a problem, the session continues.

## Limits

- One baseline per session. For a second task in the same session, run `/proveit:baseline` yourself.
- On a very large repository the first request can be delayed; the hook stops after 15 seconds.
- While the option is off, each request and each stop still starts a short Python process that exits at once.
- Claude Code has no event for "the user is about to approve this work", so automatic verification before approval is not offered. To enforce a check before merging, use your repository's own review rules.
