---
type: reference
version: 0.1.0
owner: bi-toru-to
---

# The command line

Everything the app does, from a terminal, for scripts and scheduled jobs.

## Do it all from a terminal {#commands}

Every search, save, build and collection has a `boorulab` command, and `boorulab COMMAND --help`
says what it takes.

Use it from: Command line · [All the commands](../reference/cli.md)

## Read a file's shape {#schemas}

`boorulab schema` prints the JSON Schema of a search, a collection's file or a site profile.
It lists every field the file may have, so an editor can check files as you type.

Use it from: Command line · [Save options](../reference/settings.md)

## Find out why something failed {#logs}

Add `-v` to see what BooruLab is doing, `--debug` for everything with the error's traceback,
or `--log FILE` to keep it all in a file to attach to a report.

Use it from: Command line · [Help](../help.md)

## Run any app operation from a script {#call}

`boorulab call NAME` runs any operation the app has, by name, with JSON in and JSON out, so
a script can do whatever the app can.

Use it from: Command line
