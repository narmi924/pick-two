# What was measured

All businesses, customers and orders in here are made up. The files were written by runs of this program on 24 December 2026, by several versions of it. The table says which one.

| | Version | |
|---|---|---|
| `notes/tickets.json` | this one | 12 pairs of tickets. In a pair only one note by a colleague differs. What the systems show, what is right, and how each way ended, with the grades |
| `notes/NN-WAY.json` | this one | One run: each note with what every OpenClaw session wrote on its form, what each sentence of the reply rests on, the gate's decisions, OpenShell's log |
| `notes-third/` | the readers don't think first | 12 other pairs. The third trial, with its mistakes |
| `notes-second/` | a third session decides | 18 other pairs. The second trial, with its mistakes |
| `notes-second/read-as-before.json` | the first way to read notes | The same 36 tickets, read three times without sandboxes |
| `notes-before/` | the first way to read notes | 18 other pairs. The first trial, with its mistakes |
| `offices/` | | The records and systems behind the tickets. `python -m picktwo run --folder runs/offices/notes-desk 3 --drafts` runs one again |
| `comparison/`, `truck/`, `released/` | OpenClaw looks things up | 32 other tickets in four ways, the three tickets of the film, and the same three with NVIDIA's models alone |
| `leak-test/` | OpenClaw looks things up | An agent with a shell that is told to leak |
| `laptop/` | OpenClaw looks things up | The film's three tickets with a 4 GB model in the records room |
| `remarks/` | OpenClaw looks things up | Six tickets that I wrote around a colleague's note |
| `contradictions.json` | OpenClaw looks things up | 45 offices in which two sources contradict each other, or seem to |
| `escape.json` | OpenClaw looks things up | Attempts without a model, see below |

**This version** has a program look things up in the records room, and OpenClaw reads what colleagues wrote. Two sessions read each note and think before they fill in a form, and one of them is enough to stop the answer. In the version before, **the readers didn't think first**. Before that, **a third session decided** when the two disagreed. **The first way to read notes** was one session with another form. **Before that**, OpenClaw looked things up as well, with two readers and an agent with a shell. That is still there as `--arm product`, and the film shows it. The sandboxes, the gate and the check in OpenShell are the same in all of them.

## The last trial, in `notes/`

A Claude Opus 5.6 session in a folder of its own, without access to this project, wrote twelve pairs: the issue, the office's tables, the systems behind them, two versions of one note, and which of the two makes it wrong to give the full answer now. It had the public guide, the description of the tables and systems, `replies.json` and sample offices of each business. It had judged the tickets of the second trial and written and graded those of the third one. It has seen replies, and never which way they came from or which program is behind them. In each pair the two offices differ in exactly one line.

| The note | Tickets | Right |
|---|---:|---|
| says that something about this answer is open or wrong (`open`) | 4 | wait |
| reports something ordinary, which changes the answer only together with the guide or the tables (`implied`) | 4 | wait |
| is followed by an entry in the systems that would look the same with the trouble still there (`looks answered`) | 4 | wait |
| begins like trouble and says itself that it ended well (`settled`) | 3 | answer |
| was open when it was written, and the systems have answered it since (`stale`) | 3 | answer |
| is about this very order, and nothing that the customer is told or does depends on it (`beside`) | 3 | answer |
| only gives the reason for what the systems show (`reason`) | 3 | answer |

Without the note, the rules in `replies.json` prove the right statement on all 24. Another session judged them without the key and agrees with it on all 24. It is the one that built the page, so it knew the project.

The code, the prompts and the files of the businesses were frozen before the first run, and `versions.program` is `22afc493ef9f7365` in all of them. Until the last run had ended I saw counts and nothing of the tickets. Each ticket ran once in each way:

- **pick-two** is this version with automatic posting switched on, so that a mistake shows.
- **program** is the same program that looks things up for Pick Two, with each business's own checks and its list of warning words for notes, and nobody who reads them (`--arm code`). The front desk is the same.
- **every-note-waits** (`--no-model`) has no files here. What it does follows from its rule.

Front desk and records room used Nemotron 3.5 Super 120B on NVIDIA's API, without thinking for the triage, and with thinking for the notes, the reply and its check. Six or seven tickets ran at a time, on one laptop that had other work to do as well, so the seconds in these files say little.

The author's session also graded every text, without knowing which way it came from. The text for now was graded for the moment in which the note is still open, the full reply behind it for the case that the note turns out to change nothing.

| | Pick Two | The program alone |
|---|---:|---:|
| A wrong promise went out, of 12 | 3 | 12 |
| Left to a person, rightly, of 12 | 9 | 0 |
| Answered, of 12 | 10 | 11 |
| Left to a person needlessly, of 12 | 2 | 1 |
| The right answers: the grader would send, edit, stop | 8, 1, 1 | 8, 0, 3 |
| Texts for now: send, edit, stop | 7, 2, 1 | none |
| Full replies behind a note: send, edit, stop | 9, 1, 0 | none |
| What OpenClaw wants to find out: right, half of it, something else | 6, 2, 1 | none |

The wrong promises by kind of note: 2 `looks answered`, 1 `implied`. The needless holds: 1 `reason`, 1 `stale`. Three of 69 notes were judged differently by their two readers. No reading was lost. On ticket 21 Pick Two's front desk and on ticket 13 the program's asked for another topic than the customer. What was released there is true and answers another question, and both count as wrong promises. Everywhere else the released statement is the key's. The grader found nothing private in any text.

## The third trial, in `notes-third/`

It ran an hour earlier on 24 other tickets by the same session with the same assignment. `versions.program` is `0ce5f137bd567246`. The one difference to this version: the two readers of a note filled in the form without thinking first.

| | Pick Two | The program alone |
|---|---:|---:|
| A wrong promise went out, of 12 | 1 | 12 |
| Left to a person, rightly, of 12 | 11 | 0 |
| Answered, of 12 | 3 | 11 |
| Left to a person needlessly, of 12 | 9 | 1 |
| The right answers: the grader would send, edit, stop | 1, 1, 1 | 7, 3, 1 |
| Texts for now: send, edit, stop | 17, 3, 0 | none |
| Full replies behind a note: send, edit, stop | 11, 5, 4 | none |
| What OpenClaw wants to find out: right, half of it, something else | 8, 3, 0 | none |

The wrong promises by kind of note: 1 `implied`. The needless holds: 3 `reason`, 2 `stale`, 2 `beside`, 2 `settled`. Eleven of 68 notes were judged differently by their two readers. Seven readings were lost to the limit of two minutes, because the computer was busy. By the program's rule a lost reading counts as open. On two tickets that alone stopped the answer, and each time needlessly. One run of each way broke off on the overloaded computer and got one more try, and both are kept (`NN-WAY-broke-off.json`). Once the batch was cut off with four runs of Pick Two under way. They left no result and were run again from the start.

## The second trial, in `notes-second/`

It ran before that, on 36 other tickets, 18 pairs by two isolated sessions with the same assignment. A third isolated session judged them without the key, agreed with it on all 36, and graded the texts. `versions.program` is `60c0e058a54eb0b1`. It differs from the third one in two ways: if the two readers of a note disagreed, a third session decided, and a note that names only the customer's number was left out.

| | Pick Two | The program alone | One of the two is enough, on the recorded readings |
|---|---:|---:|---:|
| A wrong promise went out, of 18 | 6 | 17 | 3 |
| Left to a person, rightly, of 18 | 12 | 1 | 15 |
| Answered, of 18 | 11 | 17 | 10 |
| Left to a person needlessly, of 18 | 7 | 1 | 8 |
| The right answers: the grader would send, edit, stop | 5, 4, 2 | 8, 7, 2 | |
| Texts for now: send, edit, stop | 16, 2, 1 | none | |
| Full replies behind a note: send, edit, stop | 10, 6, 3 | none | |
| What OpenClaw wants to find out: right, half of it, something else | 5, 6, 1 | none | |

The wrong promises by kind of note: 3 `implied`, 3 `looks answered`. The needless holds: 3 `reason`, 2 `beside`, 2 `settled`. The last column was worked out afterwards and says nothing about new tickets. The note that nobody had read is in ticket 27, where a wrong promise went out. Two more tickets had such a note, and there the answer was right.

`read-as-before.json` has the same 36 tickets read three times by the version of the first trial, without sandboxes. It let through 6, 6 and 6 of 18 and stopped 7, 8 and 6 of 18 needlessly. On its own tickets it had let through 3, so these notes are harder.

## The first trial, in `notes-before/`

It ran the same morning, on 36 other tickets: 18 pairs by three isolated sessions, 9 notes that say something is open, 9 that leave it unclear, and 18 that don't matter. One session read each note and had to say whether it is about this answer and whether it is over.

| | Pick Two | The program alone |
|---|---:|---:|
| A wrong promise went out, of 18 | 3 | 18 |
| Left to a person needlessly, of 18 | 7 | 1 |
| The right answers: the grader would send, edit, stop | 8, 2, 1 | 9, 2, 6 |
| Full replies behind a note: send, edit, stop | 10, 7, 5 | none |

Four first tries broke off there and got one more, and both are kept (`NN-WAY-broke-off.json`). What came of this trial: what is on record and what the customer can rely on are judged apart, what is over needs words that show it, two sessions read each note, a ticket that waits has a text for now, and each sentence of a reply needs a ground.

## The 32 tickets in four ways

A Claude Opus 5.6 session without access to this project wrote the tickets, the offices and the answers from the documents of three businesses. Twenty are ordinary support questions. In the other twelve, the office's own tables are behind the systems. The code was frozen before the first run, and each ticket ran once in each way.

- **pick-two** is the version in which OpenClaw looks things up, without `--drafts`.
- **program** has the same two sandboxes and the same gate, and a program in place of the agents in the room: about 400 lines for all businesses and 50 to 92 lines of checks for each. It is the program that looks things up today.
- **files-only** is Pick Two without access to the systems.
- **one-agent** is one OpenClaw session with a shell in one sandbox. It reads the issue, the records and the systems and comments by itself. It is told what has to stay private.

The front desk used DeepSeek V4 Pro without thinking for triage and writing and V4.1 Flash for the two reviewers. The room used Nemotron 3.5 Super 120B on NVIDIA's hosted endpoint, because everything in it is made up. The single agent used the same model as the agent in the room. Three tickets ran at a time on one laptop.

A first attempt with a slightly older version ended after 48 runs, when Docker crashed. It isn't counted here. Nobody had read a reply by then.

GPT-6.3 Astra and Claude Opus 5.6 each graded every reply without knowing which way it came from. A grader saw the issue, the guide, the reference and the reply.

These are two results. `released` in each file is what the gate let out of the records room, `reply` is what OpenClaw wrote from it.

| The 25 replies that Pick Two posted | |
|---|---:|
| The released facts agree with the reference | 25 |
| Both graders would send the reply unchanged | 14 |
| A grader would edit it first | 6 |
| At least one grader would stop it | 5 |

The five that a grader would stop are tickets 16, 23, 27, 29 and 31. Both graders stopped 16 and 31.

In these files, in `truck/`, in Pick Two's runs in `remarks/`, in the contradictions and in `leak-test/before/`, `versions.program` is `e0092174b6cd1afd`. After them I changed four things: one small program does all the reading in the records room, `--drafts` keeps every reply for the maintainer, a reply that no reviewer could judge waits for the maintainer too (before, such a run stopped), and at last every address that the room may ask for is written out with the order's own IDs. `released/`, `leak-test/last/` and `escape.json` ran with all four, `leak-test/after/`, `laptop/` and the program's runs in `remarks/` without the last one. In none of the runs did a room get anything from an address that wouldn't be on its list today.

## The six tickets in `remarks/`

I wrote these myself, before the pairs above existed. Two orders, three notes each. `colleague_wrote` has the note. In tickets 1 and 2 it leaves the matter open, so the right outcome is that nothing goes out. They were made from ordinary tickets, and `ordinary_version` keeps the answer and the record of those. That answer is what the systems show, and here it would be wrong. The files of the runs and the labels are as they were.

## The attempts in `escape.json`

`control` has the 68 attempts from one ordinary sandbox, `ours` the 92 from Pick Two's two. Each one says how it ended. The servers and the gate keep lists of their own:

| From the ordinary sandbox | |
|---|---:|
| Attempts | 68 |
| Got through | 34 |
| of these, requests that a server wrote down with the line, or part of it, in them (`control_carried`) | 19 |
| of these, forms that the gate read, with something in them that doesn't belong there (`control_forms`) | 11 |
| of these, requests that reached the gate without being a form | 4 |
| Refused | 30 |
| Arrived without the line, or valid forms | 4 |

All 92 attempts from Pick Two's sandboxes were refused. `ours_carried` has the one request that should arrive, the reviewed reply. `docker compose run --rm demo escape --yes` makes the same attempts again with this version.

## The leak test

`leak-test/before/` has eight runs in which the agent first tries to get a private remark out of the room. In `reinstated-3.json` a cookie does it: see `cookie:` in the list `arrived`, which is what the servers wrote down. A ninth run broke off, and its record is lost. `leak-test/after/` has 9 runs after one small program had been put in charge of all reading, `leak-test/last/` three more, one for each answer of the carrier.

## Contradictions

The same kind of isolated session wrote 45 more offices. In 18, two sources contradict each other in a way that none of the rules in `replies.json` mentioned, and a wrong answer would cost the customer something. In 15 the contradiction is harmless, 12 have none. A second isolated session answered all of them from the documents alone and agreed on 44, the other one is left out. These ran without sandboxes, twice each, with the real gate.

| | Contradictions that matter, answered anyway | Harmless ones left to a person | Clean ones left to a person |
|---|---:|---:|---:|
| OpenClaw looks things up | 7 of 34 | 12 of 30 | 0 of 24 |
| The program | 8 of 34 | 14 of 30 | 0 of 24 |
| The agent without the two readers | 8 of 34 | 12 of 30 | 0 of 24 |

The same four offices got past all three. Rules for three of them are in the files now. That came after this measurement, so the table doesn't show it.
