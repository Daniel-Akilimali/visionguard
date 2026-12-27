# Testing and measured results

Measured on 27 December 2026 on a Core i5-6300U laptop (2 cores, 4 GB RAM, no GPU used), Windows 11, HP HD Camera.

## Running the tests

```powershell
cd agent;  .\.venv\Scripts\python -m pytest                    # includes the real webcam; add -m "not camera" to skip it
cd server; .\.venv\Scripts\python -m pytest                    # SQLite; set VG_TEST_DATABASE_URL for PostgreSQL
agent\.venv\Scripts\python -m pytest tests -c tests\pytest.ini  # real agent against a real server (from the root)
cd web;    npm run build                                       # type check and build
```

## Results

| Area | How | Result |
|---|---|---|
| Vision and event engine | Unit tests on known geometry and timed sequences | pass |
| Faults | Camera unplugged and replugged (simulated at driver level), crash recovery, console security | pass |
| Webcam | Physical camera through the full pipeline | pass |
| Server | 25 tests on both databases: authentication, roles, isolation between organisations, ingest, reports, retention | pass on SQLite and PostgreSQL |
| Several API instances | 5 tests with two server processes on one PostgreSQL: live messages, commands, preview, takeover, shared sign-in limits, connection renewal | pass |
| Linux and Windows | CI: agent and end-to-end tests on Ubuntu and Windows runners | pass |
| Docker | CI: builds the images, starts Compose with Caddy, requests the API and dashboard over HTTPS | pass |
| End to end | 4 tests: consent, decline, server killed mid-session with no event lost, device revoked | pass |
| Browser | Scripted Chrome through every page, PDF and CSV download, phone-size layout | pass |
| Packaged Windows agent | Installed, launched, uninstalled; separately ran a consented session on the physical webcam | pass |

## Performance

| Measure | Value |
|---|---|
| Packaged agent, live session, nobody watching (no face in view) | about 40% of one core, 151 MB |
| Tracking a face, model time per frame | about 25 ms |
| Counting faces, per scan (twice a second) | about 45 ms |
| Looking for a phone, per look (own thread) | about 600 ms, with a pause of 0.3 to 1.5 s between looks |
| From a phone appearing to the event, two runs with still photos | 1.8 s and 1.1 s |
| Whole agent with a face, live preview and phone detection | about 95% of one core, 470 MB, 11.6 frames per second |
| Analysed frames per second on the physical webcam | about 10 (target 12) |

With a headless browser rendering two live views on the same laptop, throughput fell to 6 or 7 frames per second. Event
timing uses clocks, not frame counts, so durations stay correct.

## Detection check

40 evenly spaced frames of the 22-second reference video were labelled by eye for head direction before looking at the
predictions.

| Version of the clip | Agreement | Wrong direction on forward frames | Frames with a face found |
|---|---|---|---|
| Original | 38 / 40 | 0 / 19 | 301 / 301 |
| Half brightness | 37 / 40 | 0 / 19 | 253 / 301 |
| Quarter brightness | 32 / 40 | 0 / 19 | 249 / 301 |
| 1.8x brightness | 37 / 40 | 0 / 19 | 295 / 301 |

**Read this with care.** It is one person, one camera position and one short clip, a screen recording. Brightness was
changed in software. The clip was also used during development: it exposed a calibration fault (30 / 40 before the fix), so
these are not independent accuracy figures. They do not predict performance for other people.

## Phone and second-face detection

Measured on public photos reduced to webcam size, with a person close to the camera. Repeat with **Actions > Evaluate
detection**, or `scripts/evaluate_phone.py` and `scripts/evaluate_faces.py`.

| Phone, per single photo (two looks: whole picture and hands) | Found | Reported without a phone |
|---|---|---|
| COCO val2017: 83 with a phone, 300 without, half of those with a remote, book, laptop, mouse or cup | 86% | 4.0% |
| Open Images: 82 with a phone | 99% | see below |

The agent needs a clear look (score 0.80; reported in 0.3% of the COCO photos without a phone) or two of three looks at 0.50.
How far that lowers false alarms on video has not been measured: an object that looks like a phone keeps looking like one. Of
the 26 Open Images photos without a phone, 17 were still reported. Viewed one by one, most show another handheld
device: GPS units, music players, an e-reader, a camera, a calculator.

Nine other models or sizes were compared on the same photos. YOLOX-S found 73% of the COCO phones, YOLOX-Tiny 57% and
D-FINE-N 42% at the same score of 0.50. The input size and minimum phone size were chosen on these photos too, so expect
somewhat lower figures elsewhere.

| Second face, by its share of the picture height | 5-10% (9 photos) | 10-20% (50) | over 20% (241) | False, 300 photos with one face |
|---|---|---|---|---|
| Before (landmark model) | 0% | 16% | 62% | 0.3% |
| Now | 56% | 64% | 85% | 3.3% |

## Not tested

- **Phone detection on live webcam video** with real people, hands, phone types and lighting. All figures above are for photos.

- **Accuracy across people**, skin tones, glasses, head coverings, ages, disabilities, rooms and camera heights.
- **Gaze accuracy.** Direction logic is tested on known geometry; no labelled gaze data was available.
- **Two real people at the webcam.** Measured on photos only.
- **A person in front of the physical webcam.** Nobody was in view during those runs, so they covered capture, absence
  events and delivery. Face tracking was exercised on the reference video.
- **Physically unplugging** the camera.
- **A Docker deployment on a real server with a public domain.** CI covers `localhost` only.
- **A webcam on Linux.** CI runners have no camera.
- **Sessions of several hours**, and load with many devices.

## Validate before real use

1. Record consenting volunteers who reflect the people you will monitor, in your rooms and with your cameras.
2. Have each perform a script: look forward, read, write, turn each way, look up, leave, be joined by someone.
3. Have two people label the recordings without seeing the output.
4. Report missed and false events per hour for each event type, and compare between groups of people.
5. Adjust the profile, then repeat with new recordings. Switch off any event type that does not hold up.
