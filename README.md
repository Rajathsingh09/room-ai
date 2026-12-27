# Room AI · Project Octopus

**Does a talking puzzle gallery keep visitors in the room longer?**

At Param Foundation’s AI & Robotics Lab, we gave a gallery of puzzles a voice called Octo. A Raspberry Pi watched the doorway, decided when to speak and measured what happened on days when Octo stayed quiet.

[![The original proposal shows how the Pi sees, decides, speaks and records measurements.](docs/figures/gallery-loop.png)](docs/room-ai-project-proposal-nov-2026.pdf)

**The short answer** · Across 38 hours and 10 minutes of matched observation per condition, the voice days averaged about five seconds longer per detected entry. Five of six comparable day pairs went the other way. We found no clear evidence that speaking helped.

[Field results](#field-results) · [System architecture](#system-architecture) · [Inside the voice](#inside-the-voice) · [Replay the study](#replay-the-study) · [Original reports](#original-reports)

## Field results

We paired days by weekday from 14 November to 6 December 2026. If the camera recorded only part of a day, we compared just the hours recorded on **both** days between 10 AM and 6 PM India time.

[![Seven weekday pairs. Friday and four other pairs fell, the first Saturday rose and Tuesday had no voice estimate.](docs/figures/matched-days.png)](docs/room-ai-engagement-review-2026-12-08-simple.pdf)

| Condition | Detected entries | Estimated minutes per entry |
| --- | ---: | ---: |
| Silent | 605 | 5.37 |
| Voice | 679 | 5.46 |

**Why do the two comparisons disagree?** Each pair gets one vote when we count days. In the pooled average, each detected entry gets one vote. The first Saturday rose from 4.46 to 6.34 minutes and accounted for 180 voice entries. On Tuesday the system detected zero voice entries, so we left that estimate undefined.

A facilitator observed that an unexpected comment could break a visitor’s concentration. That suggested a different experiment. Introduce Octo before people enter, offer one clue related to the puzzle in front of them, then wait.

## System architecture

[![One USB camera feeds a Pi with three paths for recording, operator controls and active Gemini voice playback over Bluetooth.](docs/figures/architecture.png)](docs/figures/architecture.png)

*Gemini voice and the Bluetooth speaker are both active. During the study, the Pi continued counting visitors on silent days while spoken prompts were turned off.*

### Follow one visitor through the doorway

1. **See.** A Logitech MX Brio feeds a Raspberry Pi 4B. [YOLOv8n on NCNN](app/yolo_ncnn.py) detects people locally. The [tracking logic](app/experiment_core.py) uses the bottom centre of each detection as an approximate foot position.
2. **Count.** A track must cross the marked doorway segment and appear twice on the new side. A small buffer around the line prevents jitter from becoming extra entries. Losing sight of someone does not count as an exit.
3. **Measure.** Two people visible for three minutes contribute six person-minutes. Divide all detected person-minutes by detected entries in the same window to estimate time per entry.
4. **Save.** Measurements go into SQLite first. The [upload queue](app/room_cloud.py) retries delivery to Supabase using stable event IDs. A clock check holds records whose timestamps need review.

[![Visible people over time and entry counts feed the dwell estimate.](docs/figures/dwell.png)](docs/figures/dwell.png)

People can block one another and the camera can miss a crossing. The estimate cannot tell us how many distinct visitors came, whether they heard Octo or whether they solved a puzzle.

<details>
<summary>Inspect the doorway and upload decisions</summary>

![Doorway checks for position, direction, repeated detections and cooldown.](docs/figures/crossings.png)

![SQLite records flow through a clock check to Supabase. Acknowledgement marks delivery.](docs/figures/outbox.png)

</details>

## Inside the voice

The first pilot waited for someone to stay in a marked zone. The later study looked at the whole room. On voice days, the Pi checked for recent activity, an available speaker and a pause since the previous line.

[![Gemini writes a short line from text context, then a second request produces spoken audio.](docs/figures/voice.png)](docs/Room-AI-Gemini-Voice-Pipeline.pdf)

The [prompt builder](app/experiment_hardware.py) gives Gemini a short description of the room and recent lines. Octo should invite someone to try a move without giving away the solution. A [second request](app/gemini_stream.py) streams the line as audio.

> “In blue? Yes, you! Ready to try working backwards?”

*Example from the [prompt tests](app/test_voice_prompt.py).*

<details>
<summary>See the original five-second zone experiment</summary>

![Pilot slide showing how a five-second wait in a zone triggered a spoken line.](docs/figures/zone-pilot.png)

</details>

## Replay the study

Run this from the project root with Python 3.11 or later. The [calculation](study/replay.py) uses only the standard library and [seven aggregate rows](study/matched-days.json). It needs no camera, network or API key.

```sh
python study/replay.py
```

To inspect how the original observation windows were matched, start with [the study code](app/room_study.py) and [its tests](app/test_room_study.py). To run the full set of 78 software tests in a virtual environment, use the following commands.

```sh
python -m pip install -r requirements.txt
python -m unittest discover -s app -p "test_*.py"
```

This case study includes selected application modules, tests and aggregate results. The live Pi service, model weights, site calibration, visitor recordings and connection settings stay outside this package.

## Original reports

| Read | What to look for |
| --- | --- |
| [Project proposal · 9 Nov](docs/room-ai-project-proposal-nov-2026.pdf) | Why compare silent days with voice days? |
| [Voice pipeline · 27 Oct](docs/Room-AI-Gemini-Voice-Pipeline.pdf) | How the earlier prototype turned a room observation into speech |
| [Recording review · 22 Nov](docs/room-ai-recording-findings-2026-11-22-revised.pdf) | What the initial silent recordings could establish |
| [Matched study · 8 Dec](docs/room-ai-engagement-review-2026-12-08-simple.pdf) | The seven comparisons, facilitator feedback and next experiment |

*Project Octopus · Param Foundation · 2026*
