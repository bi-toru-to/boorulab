---
type: reference
version: 0.1.0
owner: bi-toru-to
---

# Language models

Let a chat app's model, or an agent, use your catalogue.

## Let a chat app's model search your catalogue {#mcp}

A chat app's model works with your catalogue through `boorulab mcp`, read-only unless you
allow saving. The README's [Language models](https://github.com/bi-toru-to/boorulab#language-models)
says what it can do and how to add it to a chat app.

Use it from: Language models · Command line · [Its setup](https://github.com/bi-toru-to/boorulab#language-models)

## Give an agent with a shell the same tools {#agent-tools}

`boorulab tool NAME key=value` runs any of the tools, and `boorulab tools` lists them.
`boorulab skill` installs the skill that teaches an agent how to use them.

Use it from: Language models · Command line
