# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-29

"""Real start of the application: main() must build its window without an error. Run in gateway\\sandbox.py, in the project folder. Exit: 0 it starts."""
import sys
sys.path.insert(0, '.')
import matplotlib; matplotlib.use('Agg')
import matplotlib.pyplot as plt
plt.show = lambda *a, **k: None
import app
app.main()
if not plt.get_fignums(): sys.exit('no window was made')
print('the application starts')
