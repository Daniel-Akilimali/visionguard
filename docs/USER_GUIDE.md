# User guide

## If you are being monitored

Nothing starts without you. When an organisation asks to monitor you, the agent shows who is asking, what will be
analysed and what they receive. Choose **Agree and start** or **Decline**.

While a session runs, the agent shows "Monitoring is on" in red, and most webcams light up. You can choose **Stop
monitoring** at any time; the organisation sees that you ended it.

**Leaves your computer:** the observation type, its time and length, measured angles, session details, and, while someone
is watching live, an outline drawing of your face made from point positions. The outline is not stored.
**Never leaves:** video and images.

For good results sit facing the camera at arm's length, with light on your face rather than behind you. Look at the
screen for the first two seconds: the agent learns your normal position. If your chair or camera moves, press
**Recalibrate**.

## Running sessions (operators)

1. **Devices > Pair a device** gives a one-time code. Enter it in the agent with the server address.
2. **Live monitoring > Send request.** Pick the device and profile. Use the same *person or reference* text each time to
   compare that person's sessions later.
3. After the person agrees, the live page shows the camera if your browser is on the monitored computer. From any other
   computer it shows the face outline. This is deliberate: video never passes through the cloud.

If the internet drops, the agent keeps recording events and delivers them when it reconnects.

## Reviewing (reviewers)

Open an event to see the measurement, choose **No concern**, **Follow up** or **Inconclusive**, and add notes. Machine
observations and human conclusions are always kept and reported separately.

Questions worth asking before reaching a conclusion:
- Is there an ordinary reason: thinking, stretching, reading a permitted sheet, someone entering the room?
- Does the person have a disability, a tic, a visual impairment or a second screen that explains the pattern?
- Was the lighting poor or the signal strength low?

## What the events mean

| Event | Raised by default when | Becomes high priority |
|---|---|---|
| Face not visible | no face for 2 s | after 10 s |
| Head turned left / right | more than 25° for 1.5 s | after 8 s |
| **Phone visible** | a phone in the hands or anywhere in view, seen clearly once or in two of three looks (about every 1 to 2 s) | immediately |
| Head down | more than 12° for 1 s | after 4 s |
| Head up | more than 16° for 2 s | after 12 s |
| Looking away | eyes off centre for 2 s, head forward | after 12 s |
| Multiple faces | two or more in two face scans (about 1 s) | immediately |
| Camera disconnected | no image for about 3 s | immediately |
| Monitoring interrupted | agent stopped, or computer slept | immediately |
| Face detected | a face appears (normal) | never |

Left and right are the person's own. The same behaviour repeated within a few seconds is merged into one event and counted
as *episodes*. All of these values can be changed under **Monitoring profiles**.

## Known limits

- **Gaze is approximate.** Glasses, glare and low cameras reduce it. Do not rely on a gaze event alone.
- **A phone is found only if the camera sees it.** One held below the desk or out of the picture cannot be detected; *Head down*
  and *Looking away* are the signs then. Dark phones on dark clothes, and phones seen edge-on or mostly covered by a hand, can
  be missed.
- Other handheld devices (music player, GPS, e-reader, calculator, small camera) are often reported as a phone. Check what it
  was before reaching a conclusion. If an object in the room is mistaken for a phone, move it, or raise *Phone certainty*.
- Beyond roughly 45 to 60° of head turn the face can no longer be tracked. A turn or a lowered head is assumed to continue for up to 4 s,
  then reported as *Face not visible*.
- Fast movement in dim light can lose the face briefly.
- A second person is noticed only if their face is visible and at least about 5% of the picture height, not from behind. A
  portrait on the wall or a face on a screen counts as a face: keep them out of view.
- Head down includes ordinary writing. For handwritten work, raise the head-down duration or switch that event off.

## Roles

| | Viewer | Reviewer | Operator | Administrator |
|---|---|---|---|---|
| See sessions, events, analytics | yes | yes | yes | yes |
| Review events, write notes | | yes | | yes |
| Export PDF and CSV | | yes | yes | yes |
| Run sessions, manage devices | | | yes | yes |
| Profiles, team, retention, audit log | | | | yes |
