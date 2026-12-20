# Domain profiles: engineering (default), cosmetic, generic core
<!--
SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
SPDX-FileContributor: Martin Otis
Created: 2026-12-19
-->

The four kinds and the derivation order hold in every domain. What changes by field is which assumptions count
as simplification hypotheses, which agreed value a tolerance is bound to, and the cues that separate a
scientific hypothesis from an incremental improvement. The active profile is the `active_profile:` line of
`.claude/CLAUDE.md`, and its data is `profiles/<name>.yaml` at the repository root. The shipped profiles are
`engineering` (the lab default) and `cosmetic`. A domain with no section below runs on the generic core and
says so. It never falls back silently to engineering and never borrows tolerances it cannot defend (rule HM6).

## Generic core (always applies)

- Four kinds, one label per record, derivation downward only.
- Every scientific hypothesis is falsifiable, specific and bound to a future work, a gap or a plan goal.
- A model's neglected assumptions are named as simplification hypotheses with a tolerance in every domain that
  builds a model. In a domain that builds none, the simplification kind has no records. That is a valid empty
  set, not a defect.

## Where a tolerance comes from

No tolerance number is written in this skill. A simplification record carries `tolerance.domain_value`: the
specification, standard, datasheet, budget or owner statement the bound is tied to, named so that it can be
revised. A bound with no named source is `DH NO-TOLERANCE`, the same as a missing bound.

## engineering (default): automation, robotics, control, path planning, diagnosis

The simplification kind earns its place here. A model of a physical phenomenon is a deliberate lossy
reduction, and the loss is a hypothesis to bound.

| Neglected assumption | Domain value the bound is tied to, and how it is defended |
|---|---|
| rigid body instead of link compliance | tip deflection under rated load against the positioning accuracy specification, or the first flexible mode against the closed-loop bandwidth (show the separation) |
| Coulomb and viscous friction, no Stribeck or thermal drift | residual torque error on identified parameters against the current-loop resolution over the duty cycle |
| lumped thermal model, no spatial gradient | predicted node temperature against the drift budget of the accuracy specification, steady state and worst transient |
| decoupled single-axis dynamics | coupled against decoupled simulation divergence, against the controller margin over the speed and payload envelope |
| quasi-static force balance in contact or grasp | inertial force against the friction-cone margin over the acceleration envelope |
| ideal discrete-time sampling | aliasing and quantization against the noise term already budgeted |
| linearization about an operating point | tracking error over the commanded range, and the stated range where the linearization breaks |
| ideal actuator, no saturation | control signal inside the saturation band over the tested trajectory |
| white-noise assumption on sensor or process noise | autocorrelation and normality of the innovation sequence inside its confidence bands |
| discretization of a mesh or time step | a refinement study showing the quantity of interest independent of the step chosen |

- A simplification that changes what the experiment measures, not only its precision, is a rival account.
  Flag it `DH KIND-COLLAPSE`.
- GEMMA and AMDEC: a failure mode ranked and then designed around is a working hypothesis about which
  mitigations hold, not a scientific claim. Keep that risk output out of the scientific register unless a
  measurement bears on it.
- Scientific cue: existing control, mechanical or thermal theory cannot predict the observed behaviour (an
  unexplained resonance, a diagnosis the physical model misses). Incremental cue: a better tuning, a faster
  solver, a new dataset on a known model. Only the first opens a scientific hypothesis. The second feeds
  the Pareto-improvement rows without one.

## cosmetic: formulations, skin, sensory

Shipped because `extract-statistic` already carries a cosmetic profile. There is usually no physical equation
model, so the simplification kind is often empty. What plays the role of the declared reduction is a proxy or a
boundary condition: in vitro performance standing for in vivo performance, a trained panel standing for
consumer preference, a storage model held constant across a claimed shelf life. Record each as a
simplification hypothesis with a measurable bound (assay against in vivo correlation, panel against consumer
concordance) so that it stays falsifiable. Statistics dominate: defer test selection and power to
`extract-statistic` and record only which scientific claim the statistical hypothesis operationalizes. The
scope guard of the profile is not enforced here. This skill types hypotheses.

## Adding a profile

Mirror how `extract-statistic` grew from one profile to two. A new domain is a new section here plus
`profiles/<name>.yaml`. The generic core is not copied into it, only the deltas: what the domain treats as a
simplification, the domain values its tolerances are tied to, and its scientific versus incremental cues. If
the active profile names no section here, the skill runs the generic core and emits one line saying so.
