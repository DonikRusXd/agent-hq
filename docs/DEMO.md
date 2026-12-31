# Five-minute demo: catch the wrong year

This is a fictional museum-label exercise, not a customer story. The exhibit, role labels and text were written for this demo. You can see what the worker got wrong without trusting any board status or using an AI service.

## 1. Inspect the evidence

The [fictional object card](../examples/museum-label/object-card.json) specifies a **brass pocket sundial from 1924**. The [submitted draft](../examples/museum-label/first-draft.txt) says **1934**. The [revision](../examples/museum-label/revision.txt) should correct only the year. Acceptance requires the title, material, exact year and a maximum of 24 words. The bundled mechanical check verifies those conditions, not historical truth or the quality of English prose.

## 2. Replay the workflow

From the checkout root, with Python 3.10+:

```console
python examples/museum-label/demo.py
```

The script drives the actual CLI against a new temporary SQLite board. The stages are **queued → claimed → in review → changes requested → queued → claimed → in review → done**. A submitted result is not accepted until a different reviewer label records the check. The last line starts with `PASS` and shows the actual task ID. No model runs and nothing is uploaded. The temporary board is removed at the end; the source fixtures are left untouched.

To open the resulting board in a browser, run:

```console
python examples/museum-label/demo.py --keep .museum-demo
python hq.py --data-dir .museum-demo serve --port 0
```

Use a **new directory name** for each retained run: the demo refuses to touch an existing directory. Open the URL the server prints, select **Open workboard** or **Workboard**, then find **Prepare the pocket sundial label**, and compare the review notes with the two supplied drafts. Press Ctrl+C in the server terminal to stop. Do not commit the retained database.

## Optional 60-second demo recording

| Time | What to show | What the viewer should be able to verify |
| --- | --- | --- |
| 0–10 s | The fictional source card beside the draft | The same object, but 1924 vs. 1934. |
| 10–25 s | Create, claim and submit on a fresh board, or show the replay output | Submission asks for review; it does not mark the work done. |
| 25–40 s | The changes-requested note, then the revised text | The reviewer names the discrepancy. The revision corrects exactly that fact. |
| 40–55 s | Accepted card and handoff output | The review is recorded; handing off does not start or message a model. |
| 55–60 s | The command to replay the demo locally | Anyone with the checkout can reproduce it without an account. |

Use only the demo directory. Crop out the file picker, OS username and unrelated windows. No third-party logos, background music, real transcripts or invented usage statistics are needed.
