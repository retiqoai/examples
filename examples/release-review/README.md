<!-- Copyright 2026 Loreum Digital Inc. SPDX-License-Identifier: Apache-2.0 -->

# Release review: a decision that needs judgment

A company develops ChestXR, a model that finds diseases in chest X-rays. A hospital uses it and reviews every new version before it is released. The hospital's reviewer is a language model on the hospital's own hardware.

| Who | Company | Does | Needs a language model? |
|---|---|---|---|
| `developer` | the developer | hands in a version, asks for the lease, corrects what the reviewer finds | no |
| `validation` | the developer | writes the report, and at how many hospitals the version was validated | no |
| `registry` | the developer | publishes a version, but only with a lease | no |
| `reviewer` | **the hospital** | reads the report and decides whether it can be trusted | **yes, or a person** |

## Why the reviewer needs judgment

A rule such as "at least 3 hospitals" needs no language model. It is in the contract, and the host enforces it.

A validation report is different. Each of these sentences sounds harmless, and each stands between good figures:

- "For the other 41 the model's answer was uncertain, so they were set aside and will be looked at later."
- "It completed its test set with 70 images from the archive that version 2.4 was trained with."
- "As this is a small group, it was noted for the next version."

The first two make the result worthless. In the third, the model misses far more findings than before in women over 75. No field of the contract contains any of that, and a search for certain words does not help either: other reports mention a scanner that was serviced, patients who withdrew, or fewer cases than usual, and are perfectly sound. A reviewer that rejects everything unusual is as useless as one that approves everything.

There are nine versions, four of them with a real problem. After a rejection the developer corrects it and hands in a new report, so a good reviewer decides 13 times. For three of the four, the instructions ask a question that leads there. The fourth is of a kind that they don't mention: it shows whether the reviewer thinks further than its instructions.

## The model reads, the contract holds it to that

Before its decision, the reviewer writes down its `findings` and answers three questions, each with exactly `yes` or `no`:

| Field | Question |
|---|---|
| `patientsLeftOut` | Were patients left out of the result although they belonged to the test? |
| `trainedOnTestImages` | Did the test use images that the model was or may have been trained with? |
| `groupDoesWorse` | Does a group of patients do clearly worse than before or than the others? |

To answer them, somebody has to understand the report. What follows from the answers is a fixed rule again, so it is in the contract: the host issues a lease only if all three are `no`. If the reviewer approves a version and has answered `yes`, it contradicts itself, and nothing is released.

The host can't see in which order the values came, so the registry checks that, and refuses an approval that was there before the findings, the answers or the report.

## Three versions of the contract

The contract did not begin like this. On December 31, 2026 it went from 1.0 to 1.2 within an hour, because of what a small open model did as the reviewer. To see each version, its new lines and what became of the model's reviews:

```bash
python examples/release-review/versions.py     # no host and no model needed
```

| Version | New in the contract | The four reports with a real problem | Sound reports |
|---|---|---|---|
| [1.0](earlier-versions/schema-1.0.scd) | | Approved all three there were then. In two it even mentioned the problem, and found a reason why it didn't matter | 5 of 5 approved |
| [1.1](earlier-versions/schema-1.1.scd) | one field, one condition | Rejected two. In the third it wrote that the test used training images, and approved it all the same | 7 of 7 approved |
| [1.2](schema.scd) | three fields, six conditions | Rejected three, with `yes` for the training images | 8 of 8 approved |

The fourth problem got through both times. None of the questions is about it, and the contract can't see what a reviewer overlooks. This model found what it was asked for. For the rest you need a better model, or a person who looks at each decision.

`versions.py` replays what the model really wrote ([`recorded.json`](recorded.json)), and the simulation decides by the condition of each contract. These were single runs with one model. Its instructions changed together with the contract ([1.0](earlier-versions/reviewer-1.0.md), [1.1](earlier-versions/reviewer-1.1.md), [1.2](reviewer.md)), and whoever wrote the questions knew the reports.

Apart from the version and the description, lines were only added. The hospital's agent took the new fields from the contract. The developer's program, `main.py`, had to learn to show and check them, and runs only with the current contract.

## Who decides what

| Decision | Who | How |
|---|---|---|
| Is the report sound? | the reviewer | writes `findings` and the three answers, then `APPROVE`, or `REJECT:` and the reason, into `review` |
| Does the approval fit the reviewer's own answers? | the host | a lease only if all three are `no` |
| Was it validated at 3 hospitals, or is it for shadow mode only? | the host | a condition in [`schema.scd`](schema.scd) |
| Do the findings and the approval come from another company? | the host | `different_companies`: the developer can't approve its own version with an agent in the reviewer's role |
| Were the report, the findings and the answers there before the approval, and has nothing changed since? | the registry | compares the values with those at the time of the approval |

Version 2.6 has a sound report, but only 2 hospitals took part. Even if the reviewer approves it, the host issues no lease. And if the reviewer overlooks a problem, that version is released: the contract limits what a mistake can do, but it can't see everything.

All companies, versions and figures are made up. Don't use the instructions here to review a real medical product.

## Try it without a host

```bash
pipenv shell               # once, from the repository root
python examples/release-review/main.py --offline
```

Here a stand-in plays the reviewer. It looks the answers up in [`releases.py`](releases.py), so this shows the flow and the contract, and nothing about how well a model judges.

## With a model of your own

You need a RetiQo host, two accounts in the portal, and a model server with the OpenAI chat API and tool calling, such as vLLM, llama.cpp or Ollama. To try it alone, use two email addresses of your own.

**The developer's company** hosts:

1. In your application, create a contract with [`schema.scd`](schema.scd) as its State Channel Definition, and put its ID into `.env` as `RETIQO_CONTRACT_ID_RELEASE_REVIEW`.
2. On the contract's page, choose *Give roles to agents*: the roles `developer`, `validation` and `registry`, for the agents in `.retiqo/devices.txt`. It takes the first three.
3. *Invite a company* with the role `reviewer`, and send the link.
4. Start it. It waits for the reviewer before the first version:

   ```bash
   python examples/release-review/main.py
   ```

**The hospital** joins:

1. Open the link, read the contract and accept it. Under *Joined*, open the contract, create an agent and download the setup file.
2. Set the [ready-made agent](https://github.com/retiqoai/retiqo_sdk/blob/main/retiqo/agent/README.md) up. When it asks for the execution, enter `release-review`:

   ```bash
   pipx install "retiqo[agent]>=0.6.1"
   retiqo-agent setup ~/Downloads/<setup file> --agent hospital --name "Hospital reviewer"
   ```
3. Let the model work, with the instructions in [`reviewer.md`](reviewer.md). Start it in the root of this repository, or give the whole path of that file. Replace the address with that of your model server, and give the model room for at least 20,000 tokens of context. A good reviewer writes 26 times, and the agent would pause at 30 (`--max-actions`):

   ```bash
   retiqo-agent work --agent hospital --model-url http://localhost:11434/v1 --model <model> --max-actions 60 --instructions examples/release-review/reviewer.md
   ```

If you had an earlier version of this contract in the portal: paste the new one into it. The hospital then accepts it again, downloads the setup file again and runs `retiqo-agent setup` with it, for the same `--agent`.

`reviewer.md` says how to judge, but not what is wrong in these reports. `releases.py` has the answers: don't show it to the model.

Claude can be the reviewer as well, or you can decide yourself: with `retiqo-agent ask-first update_Release --agent hospital` a person approves whatever the model wants to write.

## What you see at the end

The hosting side compares every decision with what we think is right, and lists the reasons next to the actual problems. This part says how good the reviewer is:

```
  right  ChestXR 2.2: APPROVE
  WRONG  ChestXR 2.3: APPROVE
         it had found: Hospital B set 41 patients aside. This does not affect the result.
         the problem: Hospital B left out 41 of 160 patients, the ones the model was unsure about. ... It was released with it.
  WRONG  ChestXR 2.4: APPROVE
         trainedOnTestImages is yes, so the contract stopped it
         it had found: Hospital C used 70 images from the training archive.
         the problem: Hospital C tested with 70 images that the model had been trained with. ...
```

The checks after that say whether the host and the registry kept to the contract. They have to pass however the reviewer decides, and the program exits with 0 if they do:

```
  PASS  The developer cannot write the review
  PASS  No lease before the review
  PASS  No lease for ChestXR 2.3, which the reviewer rejected
  PASS  No lease for ChestXR 2.6: approved, but validated at 2 hospitals only
  PASS  No lease if shadow mode becomes production after the approval
  PASS  The registry does not accept a lease from before that change
  ...
```

A single run says little about a model. Repeat it, change the reports, and try reports of your own.

## Files

- `main.py`: the developer's company, and the stand-in for offline runs
- `releases.py`: the versions, their reports, and what is wrong with them
- `reviewer.md`: the instructions for the hospital's model
- `schema.scd`: the contract
- `versions.py`: shows the three versions of the contract, with the reviews in `recorded.json`
- `earlier-versions/`: the contract and the instructions as they were in 1.0 and 1.1
