# Guided demo walkthrough

FactoryTrace AI is a synthetic industrial decision-support prototype for IND06.

1. Start with `start.bat`. If the local model bundle is absent, load the demo and train via `uv run --project backend --locked python -m app.ml train --seed 42 --test-fraction 0.20`.
2. Open Guided investigation and select one of the three bundled generator cases. Run Guided Investigation imports the demo idempotently, traces the selected batch, executes the actual RCA engine and calculates impact. Each case uses the stable observed batch code selected for the earlier Phase 5 demonstrations.
3. Inspect the focused graph, candidate evidence and full investigation workspace. The scores represent relative evidential support, with human verification required.
4. Review cross-batch inspection priorities. Change the coverage percentage and unit inspection cost in What-if Simulation. The cost is an assumed inspection budget, with no estimated change in defect outcomes.
5. Use the structured local copilot for summary, evidence or verification guidance. It reads the saved investigation and requires no credentials.
6. Download the PDF or complete impact CSV. Model Analytics shows the actual active ML artifact metrics and the version-matched recorded RCA evaluation. A new model without a corresponding RCA evaluation displays an unavailable state.

The three selectable demo cases correspond to previously evaluated furnace, material and multi-factor batches. Scenario selection uses the stable batch code only; planted labels are excluded from inference. The PDF contains the first 20 impact rows, full priority totals and candidate source references. The impact CSV contains every related batch.
