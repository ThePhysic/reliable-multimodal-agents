# Indoor inspection

A user asks “Inspect the gallery and library for the red crate.” The runtime compiles the named destinations into bounded waypoint requests. A camera captures RGB evidence at each arrival. The result identifies the inspected locations, observed objects, unavailable observations and motion history. The verifier checks the controller event chain, simulated acquisition times, image digest, expected pose and independent object labels. Camera failure yields an unresolved location. A confirmed absence requires a usable image.

```mermaid
flowchart LR
    Objective --> Intent[Waypoint and target validation]
    Intent --> Navigate[Bounded controller]
    Navigate --> Planner[Route decision]
    Planner --> Recovery[Updated route or safe stop]
    Recovery --> Capture[Timestamped RGB and pose]
    Capture --> Perception[Structured detector or TinyCLIP encoder]
    Perception --> Verifier[Trace and outcome checks]
    Verifier --> Artifact[Evidence and unresolved locations]
```

## Reproduce the inspection

Start the API and workers as described in the project README. Use the authenticated task submission endpoint with this request. The optional scenario causes the controller to discover a barrier during the first navigation attempt.

```json
{
  "kind": "inspection",
  "mode": "single",
  "objective": "Inspect the gallery and library for the red crate.",
  "parameters": {"scenario": "detour"}
}
```

Read the task and its export after execution. Each available observation contains the optical coordinate frame, map position in metres, simulated capture and delivery times, PNG bytes encoded as Base64, and the SHA-256 digest of the PNG. The default controller runs as a pure simulation step. Its durable checkpoint contains the agent-visible trajectory and newly discovered barriers. Reconstructing a checkpoint has no physical side effect.

The parser supports inspect, check, visit, search, find, locate and look-for requests over the named gallery, studio and library. Destinations can be supplied in a structured array. Conflicting text and structured requests fail validation. Red crates and blue cylinders are the two represented object classes. In the four-neighbour map, an edge is one metre and takes 2.5 simulated seconds. The controller caps movement at 12 edges. Localization loss or excessive pose age stops subsequent motion. The sensing budget permits an image age of 250 simulated milliseconds. The controller discovers barriers through attempted navigation. Its planner gets the observed status and available menu, while the verifier can consult the scene definition.

## Measured results

The frozen corpus contains 10 scenarios, 19 requested inspections, and independently specified expected statuses. Five scenarios are designed to prevent complete inspection through camera loss, camera staleness, loss of localization, low exposure, or closure of both routes to a location. A correct unresolved status counts toward status accuracy. Only a location with valid evidence counts toward verified inspection coverage. [Frozen cases](../benchmarks/embodied/cases.json)

| Controller and perception | Fully completed tasks | Verified locations | Correct statuses |
| --- | ---: | ---: | ---: |
| Fixed route, stop on new barrier, RGB geometry | 3/10 | 9/19 | 14/19 |
| Bounded rerouting, RGB geometry | 5/10 | 14/19 | 19/19 |
| Bounded rerouting, TinyCLIP | 5/10 | 14/19 | 19/19 |

The alternate route improved coverage in the detour and changed-layout scenarios. Lighting and marker position also vary across the corpus. The RGB baseline thresholds channels, checks the marker bounding shape, and abstains on unusable frames. TinyCLIP compared the same frames against three text descriptions using the video project's digest-verified, open-weight encoder on CPU. Both use the same freshness and exposure checks. Median case time was 120 ms for bounded rerouting and structured perception and 328 ms with TinyCLIP in these individual runs. TinyCLIP’s first case also loaded the model. Execution on additional room layouts, perceptually similar distractors and real camera imagery would be needed to estimate broader generalization. [Reference measurements](../benchmarks/embodied/reference-results.json) · [TinyCLIP measurements](../benchmarks/embodied/tinyclip-results.json)

| Qwen execution mode | Correct statuses | Verified locations | Model calls | Input tokens | Total duration |
| --- | ---: | ---: | ---: | ---: | ---: |
| Single-agent navigation | 19/19 | 14/19 | 19 | 2,233 | 19.33 s |
| Navigation and perception reviewer | 19/19 | 14/19 | 38 | 4,483 | 35.94 s |

Both modes used the same cases, tool versions, structured perception, motion budget, allowed decisions and pinned Qwen2.5-0.5B-Instruct GPU service. The extra specialist could abstain on a preliminary finding, which would reduce verified coverage if imposed on usable evidence. It produced no gain on these cases. Prefer the single agent for this task. The timer covers the registered tool graph and model round trips in a local driver; PostgreSQL, Kubernetes, external API latency and financial costs are outside this measurement. Per-call decisions, actor names, latency and tokens are retained. [Matched model runs](../benchmarks/embodied/qwen-results.json)

To regenerate the data from the repository root, install the platform dependencies and supply the repository root on `PYTHONPATH`. For the last command, configure `P8_MODEL_BACKEND=transformers`, `P8_MODEL_URL` and the exact `P8_MODEL_ID` of the deployed open-weight service.

```sh
python -m pytest -q tests/embodied
python -m benchmarks.embodied.evaluate --output benchmarks/embodied/reference-results.json
python -m benchmarks.embodied.agent_compare --output benchmarks/embodied/qwen-results.json
```

To rerun TinyCLIP, include the Multimodal Video Intelligence checkout on `PYTHONPATH` using its installed vision environment. Set `P8_P3_ENCODER` to its pinned TinyCLIP snapshot ending in `a2a8c6eaa2549ad66eb7c31b85022bf58273a26c`. Run `python -m benchmarks.embodied.evaluate --p3 --output benchmarks/embodied/tinyclip-results.json`. For worker dispatch, `P8_PERCEPTION_BACKEND=p3` selects this same adapter. We exercised the encoder implementation at upstream commit `a230a7e87325f2df19661039d3498c6892dd4661`. [TinyCLIP encoder](https://github.com/ThePhysic/multimodal-video-intelligence/blob/a230a7e87325f2df19661039d3498c6892dd4661/p3/vision_models.py)

## Reference-scene regression

The exhaustive reference-scene regression covers ten scenes, every ordered subset of the three rooms, and both targets. Under the bounded rerouting policy, 144 of 300 missions completed, 60 returned partial evidence and 96 remained unresolved. The 660 individual inspections matched their expected labels or abstentions. The test also checks the verified subset for each mission. Separate regression cases cover a halted checkpoint claiming arrival, a blocking event assigned to a different route, a broken checkpoint chain, withdrawn camera evidence, and a departure scheduled before capture. These measurements cover the named synthetic scenes. [Inspection tests](../tests/embodied/test_inspection.py)

## ROS 2 and spatial replay integration

The optional ROS 2 Jazzy transport maps allowlisted commands to the immutable simulator. The controller validates expiry, checkpoint integrity and the status of the requested waypoint before publishing a receipt. Observations also publish `sensor_msgs/Image` and `geometry_msgs/PoseStamped`. The client requires matching capture stamps, position and RGB digest before accepting the pair. The gateway never emits velocity or actuator commands. Run the two-process probe in a ROS 2 Jazzy environment with the standard image, geometry and string messages. The Robotics Spatial Intelligence ROS image furnished the environment for the original recorded run.

```sh
docker run --rm --network none --read-only --tmpfs /tmp --tmpfs /root/.ros \
  -v "$PWD:/p8:ro" -e PYTHONPATH=/p8 -w /p8 ros:jazzy-ros-base python3 integrations/ros2/probe.py
```

The probe discovered the blocked hall–gallery edge and navigated from the dock through the hall, library and studio to the gallery. Its camera frame at 10,160 simulated ms contained 323 matching marker pixels. Synchronized receipts and the independent verifier confirmed the inspection. Total elapsed time across three calls was 7.992 seconds including discovery and client setup. A ROS-enabled worker can select the identical transport with `P8_SIM_TRANSPORT=ros2` while `python -m p8.embodied.ros_transport` runs in the same isolated DDS domain. The deployment uses a reference topological navigation controller. Nav2, SLAM in the closed loop, physical stopping distance and physical robot operation remain validation gaps. The host inventory exposed two UVC camera endpoints and a Bluetooth serial link; a controlled mobile base and supervised test area were unavailable. [DDS results](../benchmarks/embodied/ros2-results.json)

Robotics Spatial Intelligence exposes a finalized observation contract and can run bounded primitive motions in independent simulator executions. This runtime consumes its estimated pose and timed image metadata through `p8.embodied.p4_replay`, while its interactive reference controller owns waypoint navigation. The recorded spatial integration at commit `646ea7b750e076d50f408d68f86707a665bbc8a4` returned usable tracking at 1.625 s, camera/pose loss at 2.000 s, and usable relocalization at 2.435 s. With Robotics Spatial Intelligence installed and on `PYTHONPATH`, run `python -m p8.embodied.p4_replay PATH_TO_P4_RECORDING 1625000000 2000000000 2435000000`. [Spatial observation results](../benchmarks/embodied/p4-results.json) · [Upstream spatial interface](https://github.com/ThePhysic/robotics-spatial-intelligence/blob/646ea7b750e076d50f408d68f86707a665bbc8a4/integrations/agent.py)
