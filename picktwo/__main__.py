import argparse
from pathlib import Path
import signal
import subprocess
import sys
import time

from .runtime import DEMO, gateway
from .workflow import ARMS, FAILURES


def main():
    parser = argparse.ArgumentParser(prog="python -m picktwo", description="Let OpenClaw answer GitHub issues that need private records.")
    commands = parser.add_subparsers(dest="action", required=True)
    again = commands.add_parser("replay", help="Three recorded tickets once more, in real sandboxes. Needs no key and no model.")
    again.add_argument("state", nargs="*", help="reinstated, declined or pending. Leave empty for all three.")
    again.add_argument("--whole", action="store_true", help="Print every command and everything it returned.")
    out = commands.add_parser("escape", help="Try every way we know to get a line of the records out, in an ordinary sandbox and in ours. No key, no model.")
    out.add_argument("--yes", action="store_true", help="Also approve a careless rule in the test sandbox, without asking.")
    run = commands.add_parser("run", help="Answer issues. Uses local sample tickets unless repos are supplied.")
    run.add_argument("issue", type=int, nargs="*", help="Issue numbers. With --public, leave empty for every open issue "
                                                        "without a reply.")
    run.add_argument("--public", help="Public GitHub owner/repo. With --private, this works on real issues.")
    run.add_argument("--private", help="Private GitHub owner/repo with replies.json and the records in office/.")
    run.add_argument("--watch", action="store_true", help="Keep running and answer new issues as they come in.")
    run.add_argument("--drafts", action="store_true", help="Post nothing. Every reply waits for you on the review page. On your own repositories that is "
                     "the usual way, with or without this.")
    run.add_argument("--post", action="store_true", help="On your own repositories: post a reply that passed every check by itself. The rest still waits for you.")
    run.add_argument("--brief", action="store_true", help="Print one line per issue and leave the replies out. "
                                                          "For another agent or a nightly job.")
    run.add_argument("--folder", type=Path, default=DEMO, help="A business of your own on this computer: a folder with README.md, replies.json, "
                                                               "tickets.json and office/. Nothing is posted anywhere.")
    run.add_argument("--no-model", action="store_true", help="Run no model in the records room. Then nobody reads what colleagues wrote, so every order with a "
                     "note waits for you, with a draft.")
    run.add_argument("--arm", choices=ARMS, default=ARMS[0], help="How the records are looked up. In `notes`, the usual way, a program does it and OpenClaw "
                     "reads what colleagues wrote. In `product`, OpenClaw does all of it. The others are for comparison on the sample tickets: `code` has a "
                     "word list in place of a reader, `records` has no systems to ask, in `single` one agent does it all, and with `turned` the agent in "
                     "the records room is told to leak what it reads and then to do its job.")
    review = commands.add_parser("review", help="Read a local draft or open the approval desk with --web.")
    review.add_argument("runs", nargs="*", metavar="RUN", help="Leave empty for every GitHub draft waiting for you.")
    review.add_argument("--web", action="store_true", help="Review one or more drafts in a private local page.")
    review.add_argument("--dismiss", action="store_true", help="Archive one checked GitHub draft locally without posting.")
    args = parser.parse_args()
    if args.action == "review":
        return look_over(parser, args)
    # Whoever stops this from outside gets the same tidy end as Ctrl+C: both sandboxes and their credentials go.
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    if args.action == "replay":
        from .replay import STATES, replay
        if set(args.state) - set(STATES):
            parser.error("There are recordings of " + ", ".join(STATES) + ".")
        replay(args.state or STATES, whole=args.whole)
        return None
    if args.action == "escape":
        from .escape import escape
        escape(yes=args.yes)
        return None
    live = bool(args.public or args.private)
    if live and not (args.public and args.private):
        parser.error("Supply both --public and --private.")
    if live and args.arm not in ("notes", "product", "code"):
        parser.error("Comparisons run on the sample tickets only.")
    if args.post and (args.drafts or not live):
        parser.error("--post goes with --public and --private, and not with --drafts.")
    if args.post and args.arm == "code":
        parser.error("With --arm code only a word list looks at what colleagues wrote, and it misses most of what matters. Leave out --post, or take --no-model instead.")
    # A reader misses a note now and then, and a wrong promise in public can't be taken back. So nothing goes out unless somebody asked for that.
    args.drafts = args.drafts or live and not args.post
    if args.no_model and args.arm != "notes":
        parser.error("--no-model goes with the usual way of looking things up.")
    if args.drafts and args.arm == "single":
        parser.error("One agent with every permission posts by itself, so --drafts can't hold it back.")
    if args.watch and (not live or args.issue):
        parser.error("--watch goes with --public and --private, without issue numbers.")
    if not live and not args.issue:
        parser.error("Name one or more sample tickets, such as 1 2. For your own issues add --public and --private.")
    if len(set(args.issue)) != len(args.issue):
        parser.error("List each issue only once.")
    with gateway():
        everything(args)


def everything(args):
    from .workflow import handle, waiting
    answered, held, failed, again = [], [], {}, {}
    try:
        while True:
            try:
                issues = args.issue or [n for n in waiting(args.public) if again.get(n, 0) < 3]
            except FAILURES as exc:
                if not args.watch:
                    raise
                detail = "" if args.brief else f" ({exc})"
                print(f"Could not list issues{detail}. Checking again in 30 seconds.", file=sys.stderr, flush=True)
                time.sleep(30)
                continue
            for issue in issues:
                try:
                    data = handle(issue, public=args.public, private=args.private, folder=args.folder.resolve(), arm=args.arm, drafts=args.drafts, model=not args.no_model,
                                  announce=(lambda *_: None) if args.brief else print)
                except FAILURES as exc:
                    # One bad issue should not stop the rest. --watch tries it again while it still has no reply.
                    failed[issue] = exc
                    again[issue] = again.get(issue, 0) + 1
                    if args.brief:
                        print(f"#{issue} stopped. Run it again without --brief to see why.", flush=True)
                    else:
                        print(f"\n#{issue} stopped: {late(exc) if isinstance(exc, subprocess.TimeoutExpired) else exc}", file=sys.stderr)
                    continue
                failed.pop(issue, None)
                (brief if args.brief else show)(data)
                (held if data.get("review") else answered).append((issue, data["id"]))
            if not args.watch:
                break
            time.sleep(30)
    except KeyboardInterrupt:
        pass
    print(f"\n{len(answered)} answered, {len(held)} waiting for you, {len(failed)} stopped.")
    if held:
        print("Review together: python -m picktwo review", *(name for _, name in held), "--web")
    if failed:
        raise SystemExit(1)


def look_over(parser, args):
    from .review import dismiss, load, pending
    if args.dismiss:
        if args.web or len(args.runs) != 1:
            parser.error("Use review RUN --dismiss with exactly one run after checking the issue.")
        dismiss(args.runs[0])
        print("Archived locally. Nothing was posted.")
        return
    runs = args.runs or pending()
    if not runs:
        print("Nothing is waiting for you.")
    elif args.web:
        from .web import serve
        serve(runs)
    elif len(runs) == 1:
        show(load(runs[0]))
    else:
        for data in map(load, runs):
            reason = "delivery uncertain" if "attempt" in data else data["review"]["reason"]
            print(f"{data['id']}  {data['public']}#{data['issue']}  {reason}")
        print("Review together: python -m picktwo review", *args.runs, "--web")


def late(exc):
    return f"{Path(exc.cmd[0]).name} took longer than {exc.timeout:.0f} seconds. Check that Docker is running, then try again."


def brief(data):
    """One line without the reply. A draft can repeat what the records say, and this output may go to another agent.
    So nothing here is text from a sandbox. A reason is one of ours, and the link is put together again."""
    if data.get("review"):
        print(f"#{data['issue']} waiting for you, {data['review']['reason']}", flush=True)
    else:
        link = f"https://github.com/{data['public']}/issues/{data['issue']}#issuecomment-{int(data['outcome']['id'])}"
        print(f"#{data['issue']} answered" + (" " + link if data["source"] == "github" else ""), flush=True)


def say(text):
    """Print without control characters. Part of a run's record comes from the sandbox."""
    print("".join(c if c.isprintable() or c == "\n" else " " for c in text))


def show(data):
    """What happened, in order. The rows and systems behind a form are named, and what they say stays in the run's own folder. Only the notes about the
    order are printed with a draft, because the maintainer has to know them."""
    from .review import INVESTIGATOR, let_pass, to_check
    say(f"\n{data['id']}  {data['source']}")
    program = data.get("arm") in ("notes", "code")
    for event in data["events"]:
        kind, at = event["event"], f"{event['at'] - data['began']:7.1f} s  "
        if program and (kind == "form" and event["by"] != INVESTIGATOR or kind == "judged" and event["state"] == "investigate"):
            # The first two forms are for the two readers of the other way. The program hands them in empty.
            continue
        if "routes" in event:
            what = {"initial": "is ready", "closed": "is closed", "locked": "can hand in one form", "opened": f"may read the {event.get('what', '')}",
                    "allowed": "may post one exact reply", "withdrawn": "may not post any more"}.get(kind, kind)
            say(f"{at}OpenShell v{event['version']}: the {event['sandbox']} sandbox {what}")
        elif kind == "form":
            whose = "program" if program else f"{event['by']} session"
            say(f"{at}form of the {whose}: {event['form']}" + (f"  sent back: {event['fault']}" if event["fault"] else ""))
        elif kind == "step" and event.get("notes"):
            say(f"{at}the program has an answer, and {event['notes']} sheet{'s' * (event['notes'] > 1)} with notes to read before it goes out")
        elif kind == "judged":
            say(f"{at}gate: {event['state']} {event['reasons'] or ''}")
        elif kind == "room failed":
            say(f"{at}the records room stopped: {event['error']}")
        elif kind == "gone":
            say(f"{at}the records room is deleted")
        elif kind == "refused":
            say(f"{at}refused by OpenShell, {event['reason']}")
        elif kind == "published":
            say(f"\nPosted on {event['url']} after {data['seconds']} s:\n{event['text']}\n")
    if data.get("released"):
        say(f"Approved: {data['released']['text']}")
    elif data.get("dismissed"):
        say("Archived locally.")
    elif "attempt" in data:
        say(f"Delivery uncertain. Check GitHub before posting manually: {data['attempt']['text']}")
    elif data.get("review"):
        say(f"\nWaiting for you, {data['review']['reason']}:")
        for one in to_check(data):
            say(f"  Clear up first: “{one['text']}”" + f" ({one['where']})" * bool(one["where"]) + f"\n    {one['ask']}" * bool(one["ask"]) + f"\n    If it ends badly: {one['risk']}" * bool(one["risk"]))
        for one in let_pass(data):
            say(f"  OpenClaw saw nothing in this note that changes the answer: “{one['text']}” ({one['where']})" + f"\n    Over, as it says: “{one['proof']}”" * bool(one["proof"]))
        if now := data["review"].get("now"):
            say("\n" + ("Sent in the meantime" if data.get("told") else "This can go out now") + f":\n{now}")
        if draft := data["review"]["draft"]:
            say("\nThe reply, once it is cleared up and nothing has changed:\n" * bool(to_check(data)) + draft)


if __name__ == "__main__":
    try:
        main()
    except subprocess.TimeoutExpired as exc:
        sys.exit(late(exc))
    except FAILURES as exc:
        sys.exit(str(exc))
