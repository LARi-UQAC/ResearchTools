<!--
SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
SPDX-FileContributor: Martin J.-D. Otis
Created: 2026-11-05
-->

# Batch report - loop $loop ($assessment_type)

Numbers only: computed by batch_stats.py from the totals of each report. No comment text, no
quotation and no name appears here; reports are named by their id.

| Measure | Value | Band |
|---|---|---|
| Reports counted | $n | |
| Mean (percent) | $mean | $mean_band |
| Sample sd (percentage points) | $sd | $sd_band |
| Verdict | $verdict | |

- Reasons: $reasons
- Outliers (|z| over $outlier_z): $outliers
- Excluded (incomplete): $excluded
