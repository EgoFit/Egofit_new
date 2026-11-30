# Workout insights

`GET /api/v1/ai/workout-insights/` summarizes existing training records. It
reports session completeness, completed-set volume, adherence, recent workload
changes, RPE/RIR effort patterns, and estimated strength trends. Zero previous
workload is treated as a new baseline.

The analysis uses transparent rules and is advisory; it never changes a
training program or creates a health diagnosis. NumPy and Pandas may accelerate
aggregation when installed, with a standard-library fallback.
