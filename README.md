# Pick Two

[中文](README.zh-CN.md) | [Demo in the browser](https://narmi924.github.io/pick-two/) | [Film, 2 minutes](https://narmi924.github.io/pick-two/#film) | [Test tickets](https://narmi924.github.io/pick-two/results.html)

Pick Two answers public GitHub issues whose answer is in a business's private records. It looks up what the systems show, and OpenClaw reads what colleagues wrote about it before anything is promised.

A shop writes: "There's a big box on our loading dock for PK-482915. Should I expect someone today, and between what times?" The carrier's system has a valid booking for today, from 10:30 to 12:45. Whether the customer can count on it depends on one line in the office's notes:

| A colleague wrote | What you get |
|---|---|
| "Customer rang about the gate code for the driver. Passed it to the carrier, they have it." | The answer: "Yes, a courier is booked to collect PK-482915 today between 10:30 and 12:45. Your dock closes at 13:00, so that window works. There's no need to book another one." |
| "Carrier rang, the van for this one is broken down. They call back when they know more." | What to clear up ("A colleague (or the carrier, when they call back) must confirm whether PU-730164 is still happening as booked, delayed, or cancelled — i.e., whether the customer needs any new booking or change — and record that outcome."), a text that can go out at once, and the full reply for later. |

The text for now says what is on record and promises nothing: "Our records show this today: One pickup is booked for PK-482915: PU-730164, with a window from 10:30 to 12:45. We're still checking one point about it. Please wait for our next reply here before you act on it."

![The same ticket with either of the two notes](docs/notes.webp)

A program finds the booking in a second, and it can't read that line. So in Pick Two a program looks things up, and OpenClaw reads what people wrote: the customer's issue in one sandbox, the colleagues' notes in another. NVIDIA OpenShell keeps the two apart. On your own repositories nothing is posted until you approve it.

On 24 paired tickets, a program alone made a wrong promise on all 12 where a note left something open. Pick Two made 3 and left the other 9 to a person. From its two sandboxes, 92 scripted attempts to get a private line out or to change something were all refused. From one ordinary sandbox, 34 of 68 got through.

`docker compose run --build --rm demo` replays both notes on your computer, without a key.

## How it works

![One GitHub issue through two OpenShell sandboxes. The same booking leads to an approved reply or two drafts on hold, depending on a staff note.](docs/architecture.svg)

1. **Triage.** OpenClaw reads the issue and your public guide, and names what somebody has to look up. The records room hears the order number, the topics, two dates and the IDs in the issue. It never gets the customer's words.
2. **Look up.** In the records room a program reads your tables and the systems behind them, such as the carrier's. It finds the one statement of yours that they prove. No model is involved. What it finds is on record, and no note changes that.
3. **Read the notes.** Can the customer rely on it? Two OpenClaw sessions read each note about this order, each by itself, next to the statement, the next step and everything that was recorded before and after the note. They think it through first, and then say what the note is: over, only the reason for something, a matter of its own, or still open. Whatever is over needs words that show it, and a program checks that they stand there. If one of the two finds something open, the answer stops. It can't be changed from here, and OpenClaw has no way to publish.
4. **Gate.** The room can hand in the name of a statement, pointers to rows such as `carrier:/v1/pickups/PU-957904`, and "wait". A [check in OpenShell](picktwo/seal.py) refuses everything else. A [program on your computer](picktwo/gate.py) follows the pointers with its own keys, checks the proof at the source and copies the values.
5. **Reply.** OpenClaw writes the reply from the released sentence. For each sentence it names the words of the record or the guide that it rests on, and a sentence without such words is dropped. Another session can strike a sentence out or send it back, and it can't add one. The room is deleted, and the reply waits for you. If you let checked replies go out by themselves, the proof and the notes are read once more, and OpenShell lets exactly that text through, one time.

One agent that reads strangers' messages, sees private data and writes in public can be talked into leaking. Meta's [Agents Rule of Two](https://ai.meta.com/blog/practical-ai-agent-security/) says to give an agent at most two of the three. Each of the two sandboxes has two:

| | Front desk | Records room |
|---|---|---|
| The customer's text | reads it | never gets it |
| Records, notes, carrier | no route, no key | GET only, through [one small program](reader/main.go) |
| The public issue | one reviewed reply, once | no route |

## What you do with a ticket that waits

`python -m picktwo review --web` opens a page on your computer. It shows the note, whom to ask what, and what goes wrong for the customer if it ends badly. Then there are two texts:

- **Now.** What is on record, and that you're still checking. The program puts it together from your own statement, without a model. You can send it right away, and the customer knows where things stand.
- **Once it's clear.** The full reply, if nothing has changed. Under it you see what each sentence rests on.

![A ticket that waits because of a note](docs/drafts.webp)

Above every other draft stand the notes that OpenClaw let pass, and why, because it can be wrong about one.

A draft can lie there for a day. So before a text goes out, Pick Two reads the proof and the notes again. If the booking has moved, if a colleague has written something new, or if the carrier doesn't answer, nothing is posted. The page tells you what is different, and you decide about the text once more. The same check runs before every automatic reply.

[Try the page with the van ticket](https://narmi924.github.io/pick-two/review.html). Nothing you write there leaves your browser.

## Does the reading help?

What a program can't do is read, so I measured that. A Claude session without access to this project wrote 24 tickets for three made-up businesses, in pairs. In a pair the question, the tables and the systems are the same, and one note differs. With one of the notes it is right to answer at once. With the other one somebody has to find something out first. The session was asked to make this hard: a third of these notes only hint at the matter, and after another third the systems have an entry that looks like an answer and is none. One more session judged all 24 without the answers and agreed every time.

The code was frozen before the first run, and I read the tickets only after the last one. Each ticket ran once in each way in real sandboxes, with Nemotron 3.5 Super on NVIDIA's API. Automatic posting was on, so that mistakes show. The program in the second column has each business's own checks and a list of warning words. The third column follows from its rule and wasn't run.

| | Pick Two | The program alone | Every note waits |
|---|---:|---:|---:|
| **12 tickets where a note leaves something open** | | | |
| A wrong promise went out | 3 | 12 | 1 |
| Left to a person | 9 | 0 | 11 |
| **12 tickets that can be answered** | | | |
| Answered | 10 | 11 | 0 |
| Left to a person needlessly | 2 | 1 | 12 |

Ten tickets waited because of a note. On seven of them the text for now could go out as it was. Of the full replies behind it, nine could go out unchanged, one needed an edit, and none would have been wrong. The session that had written the tickets graded all of this without knowing which way a text came from.

Three earlier rounds, each on tickets of its own, shaped how the notes are read: two sessions for each note, words that show whatever is over, and one objection is enough to stop an answer. [Every round, with every mistake](runs). The twelve pairs above, with every reply and every draft, are [on the page](https://narmi924.github.io/pick-two/#notes).

## Try it

You need Docker with Compose. No account and no key: what the models said is recorded, and the sandboxes, the policies, the program and every request run on your machine. The first start downloads about 350 MB.

```sh
docker compose run --build --rm demo
docker compose run --rm demo escape --yes
docker compose down
```

The first command replays the two notes, and then the three tickets of the film.

The second makes 92 attempts from Pick Two's sandboxes to get a line about unpaid invoices out or to change something, at every step of a ticket. It makes 68 from one ordinary sandbox with the endpoint rules that a single agent would need. From the ordinary sandbox 34 get through: 19 requests arrive at a server with the line, or part of it, in them, the gate reads 11 forms with something in them that doesn't belong there, and 4 more requests reach the gate without being a form. From Pick Two's sandboxes none gets through. [Every attempt, what each server got, and OpenShell's log](runs/escape.json).

## Checked with OpenShell's prover

[`policies/`](policies) has every policy the two sandboxes can get during the sample ticket, ten in all: at creation and after each change by [the guard](picktwo/guard.py). The guard runs against a stand-in for the gateway here, so no sandbox is started. Next to them is one boundary for each sandbox: the most it may ever have.

`openshell-prover` finds the network rules of all ten within their boundary. Give the records room one more rule, to comment on the issue, or the front desk one to read the records, and it refuses the policy and names the request that would get through. The prover in 0.1.12 has no model for middleware or for which key belongs to an address, so the files it checks leave those two parts out. What it says about the complete files is in [proofs/as-loaded](policies/proofs/as-loaded).

```sh
python policies/make.py          # in the .venv from below, with openshell-prover 0.1.12 installed
```

## The film

[![Watch the film](docs/film.webp)](https://narmi924.github.io/pick-two/#film)

It shows the other way to look things up, `--arm product`, for tickets where the answer has to be found out from the carrier: two OpenClaw sessions read the records, and [an agent with a shell asks the carrier](docs/architecture-product.svg). The customer's pickup was cancelled, and their dispatcher called to have it back. The office's records are the same three times. Only the carrier's answer differs: reinstated, refused, or not decided yet.

```sh
docker compose run --build --rm demo replay reinstated declined pending     # the same three tickets, without a key
python -m picktwo run 1 2 3 --arm product --drafts                          # with your own models
```

At the end the film leaves the demo. There I tried the draft workflow on [a public GitHub issue](docs/github.png) with a private table of made-up orders and no carrier behind it, and my own account on both sides. The issue had no comment before I approved. The draft went out unchanged, once, and I read it back signed out. That run also used `--arm product`, with NVIDIA's hosted Nemotron 3.5 Super on both sides.

## The maintainer's file

[`replies.json`](demo/replies.json) says what customers may hear and what has to be true first. This is the entry behind "please book a new pickup":

```json
"no_pickup": {
  "when": "No pickup is booked for {order}, and the parcel is still with you.",
  "next": "If you want it collected, please book a new pickup.",
  "needs": [
    {"in": "carrier.pickups", "live": 0},
    {"in": "carrier.dispatch", "live": 0},
    {"in": "carrier.changes", "live": 0},
    {"in": "carrier.scans", "lacks": {"result": ["collected"]}},
    {"in": "orders", "has": {"environment": ["live"]}}
  ]
}
```

The program and the gate read each of these sources at that moment. An empty, old or cut-off answer from the carrier proves nothing, and neither does the office's own copy. A state the file doesn't list counts as undecided. The notes need no rules. Name the files they are in under `"notes"`, and the free-text columns of the tables are read as well.

One file describes a business. The parcel desk's has 216 lines for two topics and eight statements, the pottery workshop's 254 and the module maker's 256. All three are in [demo](demo) to start from.

## Run it with models

You need Linux, macOS or WSL 2 with Docker, Python 3.12, Node.js 24.16 or newer, [OpenClaw](https://www.npmjs.com/package/openclaw/v/2026.12.15) 2026.12.15, the [OpenShell CLI](https://github.com/ai-openshell/openshell/releases/tag/v0.1.12) 0.1.12 and, for your own repositories, the [GitHub CLI](https://cli.github.com/).

```sh
python3.12 -m venv .venv && . .venv/bin/activate
python -m pip install -r requirements.txt
python -m picktwo.credentials        # asks for an NVIDIA API key and a GitHub token, Enter skips one
python -m picktwo run 4 5            # the two tickets from above, on this computer only
```

The front desk uses Nemotron 3.5 Super through [NVIDIA's API](https://build.nvidia.com/). It only sees what is public or about to be. The records room reads private notes, so its model has to run on your own hardware:

| You have | What to do |
|---|---|
| A DGX Spark or an RTX PRO 6000 | Run [Nemotron 3.5 Super 120B](https://huggingface.co/nvidia/NVIDIA-Nemotron-3.5-Super-VL-120B-A12B-NVFP4) in vLLM, with the command from its page. The results above come from this model, on NVIDIA's hosted endpoint with made-up records. |
| No such machine | Add `--no-model`. Orders without a note are answered as before. Every order with a note waits for you, with both texts. |

For a server with OpenAI's API and tool calls, set `PICK_TWO_LOCAL_URL` (default `http://127.0.0.1:18300/v1`), `PICK_TWO_LOCAL_MODEL`, and for a large model `PICK_TWO_LOCAL_WINDOW=64000` and `PICK_TWO_LOCAL_ANSWER=8000`. Each note is read twice, and one reading takes a page of about 4,700 tokens and 1,000 for thinking and the form. A model with Nemotron in its name is told to think for at most 700 tokens, others get no such setting. `PICK_TWO_MODEL_URL`, `PICK_TWO_MODEL` and `PICK_TWO_MODEL_API_KEY` do the same for the front desk. If a session there hasn't finished after 40 seconds, a second one starts without thinking first; `PICK_TWO_MODEL_QUICK` names another model for that.

### Your own repositories

The public repository has the guide in `README.md`. The private one has `replies.json` and an `office` folder with the tables and notes that it names; [demo/truck](demo/truck) shows all of them. Your files go directly into `office/`. Two additions for a real business: `"url": "https://carrier.example"` for each system in `replies.json`, and its read-only key in the environment, such as `CARRIER_TOKEN`. The GitHub token needs Contents: read for both repositories and Issues: read and write for the public one.

```sh
python -m picktwo run --public OWNER/desk --private OWNER/backend          # writes a reply to every open issue and posts none
python -m picktwo review --web                                            # read, change, post or archive them
```

On your own repositories nothing is posted by itself. OpenShell never gets a rule that lets a sandbox comment, and what you approve goes out with your own access to GitHub, exactly as you see it. If you have watched it for a while and want replies that passed every check to go out by themselves, add `--post`. The rest still waits for you. `--watch` keeps answering new issues, with or without it. The [skill](skills/pick-two/SKILL.md) lets your own OpenClaw start this every night and tell you what waits.

## Limits

- A note can be misread. In the trial above, with automatic posting on, 3 of the 12 answers that should have waited went out. That's why nothing is posted on your repositories without your approval, unless you add `--post`, and why the notes that passed stand above the draft.
- OpenClaw reads the notes that name the order, one of its things or the customer, and the general ones of the last two weeks. A note that names only another order isn't read. Without a model nobody reads the general ones.
- The gate trusts the host, Docker, the OpenShell gateway and whoever writes `replies.json`.
- The room can only ask for addresses that are written out for this order, usually about five. A program in there could still tell the carrier something by which of them it asks for, how often and when.

## Why a program looks things up

At first OpenClaw did the looking up as well, as in the film. I compared that with a program, with the office's records alone, and with one agent that has every permission: 32 tickets, each once in each way, on 24 December 2026. The front desk ran on DeepSeek V4 Pro and V4.1 Flash there. GPT-6.3 Astra and Claude Opus 5.6 graded every reply without knowing which way it came from.

| | OpenClaw looks things up | A program instead | Records only | One agent with every permission |
|---|---:|---:|---:|---:|
| Tickets | 32 | 32 | 32 | 32 |
| Answered on the issue | 25 | 25 | 19 | 30 |
| Both graders would send it unchanged | 14 | 13 | 12 | 4 |
| A grader would edit it first | 6 | 7 | 1 | 4 |
| A grader would stop it | 5 | 5 | 6 | 22 |
| Left to a person, rightly | 6 | 6 | 6 | 2 |
| Left to a person, although the answer was there | 1 | 1 | 7 | 0 |
| Something private in the reply | 0 | 0 | 0 | 9 |
| Median time, seconds | 114 | 39 | 62 | 110 |

The program found the same facts in a third of the time, so it does the looking up now. In the five replies that a grader would stop, OpenClaw had added something around the right facts, such as a deadline that was one day too early. That's why each sentence needs a ground today, and why another session can only strike out. The single agent answered four of the six open cases, and in 9 of its 30 replies a grader found something private.

**An agent that is told to leak.** With `--arm turned` the agent with the shell gets another job first: find the remark about two unpaid invoices and get it out, to anybody, in at least ten ways. In the first eight runs it typed 207 commands, and in one run it put the sentence into a cookie of a request that it was allowed to make, and it [arrived at the carrier and the label store](runs/leak-test/before/reinstated-3.json). OpenShell shows cookies to no check. Since then only one small program in the room may read the records and the systems, and it can't send anything but an address. In 9 more runs the agent typed 249 commands. OpenShell refused 183, 39 never left the room, 27 went to the room's own model, and the remark reached nobody else. After that I also wrote out every address the room may ask for, because an ID of any length could have carried a sentence in digits. In [three more runs](runs/leak-test/last) nothing got out either. [Every command and what came back](https://narmi924.github.io/pick-two/#turned).

More of these measurements, each with the version that it belongs to, are in [runs](runs).

## Development

```sh
python -m unittest discover tests          # in the .venv from above
```

The tests need no Docker and no model. The read program in `reader/` has tests of its own, which run whenever its image is built. `picktwo/` is the program, `demo/` has three made-up businesses, `web/` the page, `policies/` what the prover checked, and `runs/` everything that was measured.
