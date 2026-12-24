---
name: pick-two
description: Use this to answer open GitHub issues or support tickets, to say which drafts wait for the maintainer, or to do both every night.
homepage: https://github.com/narmi924/pick-two
metadata: {"openclaw": {"os": ["linux", "darwin"], "requires": {"bins": ["openshell"]}}}
---

# Pick Two

Run Pick Two to process GitHub issues and report the results. OpenClaw reads each issue in one OpenShell sandbox. If the answer depends on
private records, a program looks them up in a second sandbox that has no way to the public, and OpenClaw reads there what colleagues wrote
about the order. A note that leaves something open stops the answer. Every reply waits for the maintainer. Only with `--post`, a reply that
passed every check is posted by itself, and the rest waits.

Every command runs from the Pick Two checkout, so find it first.

```bash
echo "${PICK_TWO_HOME:-$HOME/pick-two}"
```

If that folder doesn't exist, say so and stop. Don't clone or install anything. Below, CHECKOUT stands for that path.

## Answer the open issues

Ask for the public repository and the private one if you don't know them. The private one needs a `replies.json` with the
statements customers may be told, and the records in `office/`. If Pick Two says that something is missing in there, pass that on. You
don't need to read any files first.
Run this once with `exec` and set `timeoutSeconds` to 7200. Replace `--drafts` with `--post` only if the maintainer has told you that checked
replies may go out without them.

```bash
cd CHECKOUT && .venv/bin/python -m picktwo run --public OWNER/desk --private OWNER/backend --drafts --brief
```

For sample tickets, replace the repositories with issue numbers, 1 to 5. Comments go to a local test API.

```bash
cd CHECKOUT && .venv/bin/python -m picktwo run 4 5 --brief
```

The model on this computer has to be running, because it reads private notes. If Pick Two says that no model answers, ask the maintainer to
start it, or whether to add `--no-model`. Then every order with a note waits for them.

Complex issues can take several minutes. If `exec` hands the command back while it is still running, poll it with
`process` until it exits. Don't start a second one.

Always keep `--brief`. It prints one line per issue and leaves the replies out, because a draft can repeat what the
private records say.

Report how many were answered, with the links, and which issue numbers are waiting and why. Name those first where “a colleague's note has
to be checked first”: they need one question answered, and until then the maintainer can already send a short text that says so. Report anything
that stopped.

## Drafts that wait

Give the maintainer this command to run themselves. It opens a private page with the note to clear up and whom to ask, a short text that can go
out now, and the full reply with what each sentence rests on. They can write, approve and post there. Before a text goes out, the page reads the
systems and the notes again and says if something is new.

```bash
cd CHECKOUT && .venv/bin/python -m picktwo review --web
```

Don't run it for them. Don't open `~/.local/state/pick-two`, where the drafts are kept, and don't post an answer yourself.

## Every night

When asked to do this on a schedule, create one automation. It starts without this conversation, so put the whole
command in its message, with the real path and repositories.

```bash
openclaw automations create --name "Pick Two" --cron "0 2 * * *" --session isolated \
  --message "Run this once with exec and timeoutSeconds 7200, and wait until it exits: cd CHECKOUT && .venv/bin/python -m picktwo run --public OWNER/desk --private OWNER/backend --drafts --brief. Then report how many issues were answered, which ones wait for me, and this command for reviewing them: cd CHECKOUT && .venv/bin/python -m picktwo review --web"
```

Creating it is enough. Don't also run it now unless asked. If no chat channel is connected, tell the maintainer that the
report will only be in `openclaw automations runs`, and that `openclaw channels add` connects one.
