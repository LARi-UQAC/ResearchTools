<!--
SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
SPDX-FileContributor: Martin J.-D. Otis
Created: 2026-12-19
-->

# Critical reading of a product quote (camera + small computer + app)

Read every source document before pricing anything. A quote written by a client, or
drafted with a chat assistant, mixes validated requirements with proposals nobody
approved. Each finding becomes one row of the problems table (ID, finding in the
quote, problem, correction) and, when it changes the work, a task or a risk.

## Ask before writing (AskUserQuestion)

Ask when two documents disagree, or when an idea is unclear: scope (technical
delivery versus research), hardware family, pricing constraints (banks per session),
start date. State the origin of each divergence (document, page or image) in the
question.

## Checklist

| Area | What to look for | Typical correction |
| --- | --- | --- |
| Two bills of materials | An image and the text give different parts and totals | Treat both as ideas, add a hardware selection task with a comparison grid |
| Consumer versus industrial parts | Hobby boards, microSD, no enclosure rating, no EMC data | Require pre-certified parts: CSA C22.2 No 62368-1, ICES-003, IEC 61000-6-2/-4, IEC 60529, IEC 60068-2-6/-27 |
| Compute sharing | "One small computer for several panels" with ribbon-cable cameras | Network PoE cameras and a shared edge computer, capacity measured |
| Reliability target | "> 99 %" with no unit | Separate false present, false absent and uncertain rates on filtered decisions; count decisions per day to show the alert volume |
| Retraining | "N images per configuration" and "calibration in minutes" | Generic model trained once, calibration from full and empty images |
| Mounting and optics | Wide-angle camera on an arm above the panel | Optical study before purchase: distance, angle, resolution at the smallest object, occlusion, head clearance |
| Architecture | Web app hosted on the edge device but multi-site management required | Two tiers: edge vision, central server for users, history, alerts |
| Network and radios | Wi-Fi assumed in a plant, boards with built-in Wi-Fi or Bluetooth | State it as a hard requirement: no Wi-Fi and no Bluetooth on cameras and edge computers (cybersecurity), a radio merely disabled in software does not qualify; wired Ethernet and PoE only, on a dedicated network with no connection to the client's industrial (OT) network; users reach the central server only through the client's business network behind an approved firewall; offline buffer, security file for the client IT (IEC 62443) |
| Capture trigger | Fixed-interval capture every few seconds | Capture triggered by motion (camera with built-in motion detection over Ethernet, or a wired motion sensor), decision on the stable image after the person leaves, plus a capture at each scheduled check so a missed motion is recovered; add a missed or false trigger risk |
| Detection method | Research-grade comparison of many vision methods for a fixed-slot, high-contrast panel | Difference with a full-panel reference per slot, slot masks from full and empty images, ArUco registration, state recomputed at every capture (no +1/-1 counter), person detection only as a trigger; other methods move to future improvements |
| Client capacity | A client able to design, buy, install and document | Move its share to `client_tasks` (hardware sourcing and certification, assembly, validation images, privacy assessment, site installation, user manual), cut the provider hours and add a dependency risk on those deliverables |
| App platform | Native app in images, web app in text | Progressive web app plus e-mail, native app excluded |
| Location claims | "Find a tool in the plant" | Only the storage location is known to a fixed camera |
| Personal data | Badge or user identification, images of workers | Optional feature, privacy impact assessment (Quebec Law 25), no person image kept |
| Licences | Ultralytics YOLO and similar | AGPL-3.0 or commercial licence: inventory and permissive alternatives |
| Competitor claims | "Better than product X" | Remove unproven claims, recommend a patent search (excluded) |
| Camera options | Day and night IR switching | Disable IR, fixed exposure, controlled LED lighting |
| Certification | Excluded from costs | List the standards, exclude accredited lab tests explicitly |
| Local code generation | Code produced by a local model | Hours = plan design, review, validation; state the measured generation rate and whether machine time is billed |

## Pricing traps

- A bank of hours is billed whole: a remainder shorter than price / rate hours is
  cheaper at the blended rate. Balance the Gantt so each session load is close to a
  multiple of the bank size, otherwise the per-session optimum drifts away from the
  theoretical one.
- Mitigation is not free. When base hours are small, mitigation can cost more hours
  than the contingency it removes. Report the net effect with `\ppEcartMitigation`
  and `\ppSensEcart`, never a hand-written claim.
- A quote judged too expensive gets a minimal first version (V1). Every feature left
  out is an `improvements` entry with indicative hours, and every figure draws it as a
  yellow box (`fill=yellow!40`) carrying its A-number, so the reader sees the V1
  boundary in each picture.
- A product with a server states how each tool is identified (one slot per tool,
  slot-to-tool table filled at calibration) and how tools are counted (recomputed
  from slot states, never an incremented counter), and shows the server internals
  with an append-only access audit log.
