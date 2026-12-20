# NovaForge Components synthetic manufacturing data

**FactoryTrace AI · Team Nova · Phase 1**

NovaForge Components is a fictional metal-component factory producing precision steel brackets.
The offline simulation creates linked ERP, MES, SCADA, CMMS, and QMS observations. Its numerical
relationships define a reproducible synthetic benchmark for investigation and evaluation.
All identifiers, equipment, material characteristics, and operating conditions are generated.

## Run and configure the generator

From the repository root after setup:

```sh
uv run --project backend --locked python -m app.synthetic --config data/generator_config.example.json --output data/demo-copy
```

The included [default dataset](../data/demo/metadata.json) was generated using seed 42 and
2,400 batches. The CLI accepts `--seed`, `--batches`, `--config`, and `--output`. Seed and
batch-count flags override a configuration file. Generate into a new output directory.
Existing destinations are rejected to protect previous datasets.

| Parameter | Default | Meaning |
| --- | --- | --- |
| `seed` | 42 | NumPy seed (0 to 2³²−1) |
| `batch_count` | 2,400 | Number of batches (1–100,000); smaller counts support tests |
| `start_at` | 2025-01-01 06:00 UTC | Fixed release start, with explicit UTC offset |
| `arrival_interval_minutes` | 30 | Batch release interval, with ±20% jitter |
| `batches_per_lot` | 4 | Maximum number of batches supplied by a material lot |
| `samples_per_stage` | 4 | Sensor readings per monitored operation (3–20) |
| `maintenance_every_runs` | 30 | Completed operations between preventive services |
| `maintenance_duration_minutes` | 45 | Equipment downtime for each service |
| `sensor_noise_scale` | 1.0 | Multiplier for measurement noise, from 0 to 3 |
| `scenario_weights` | Normal 60%, A–F 5% each, controls 10% | Fractions summing to 1 |

The generator uses six independent NumPy random streams for scheduling, case assignment,
material properties, latent physics, measurements, and inspection outcomes. Scenario quotas
are converted to integer counts using largest remainders and randomly assigned to release
positions. UUID-based natural keys derive from generator version, canonical configuration,
table prefix, and record sequence. With the same pinned environment and configuration,
all exported records, metadata, and checksums are reproducible. Changing the seed changes the
dataset namespace and observations.

## Factory scheduling

| Stage | Equipment count | Operation duration (minutes) |
| --- | ---: | ---: |
| Raw material reception | 2 | 12–18 |
| Furnace and heat treatment | 3 | 52–70 |
| Controlled cooling | 3 | 32–43 |
| CNC machining | 4 | 25–45 |
| Assembly | 3 | 14–24 |
| Final quality inspection | 2 | 14–20 |

Each manufacturing order contains 70–160 pieces and consumes 0.72–0.85 kg per piece.
Material lots are shared among batches with compatible material properties and receive a
mass allowance of 3–18% above their allocated consumption. Lot receipt precedes batch
release. The schedule assigns compatible available equipment and allows 3–10 minutes between
successive operations. Machines have initial commissioning records seven days before the
first release, plus preventive maintenance intervals that make them temporarily unavailable.
Every run starts after its previous stage and any preceding equipment maintenance. The
final inspection ends at batch completion.

## Simulated physical relationships

Latent conditions vary by batch. The observations include quantized sensor noise around
these conditions. Material sulfur is shared consistently by all batches consuming a lot.

| Cause | Nominal variation | Planted deviation | Normalized stress |
| --- | --- | --- | --- |
| A — Furnace temperature | 850°C target, offset distributed normally (mean 0, SD 5°C) | Offset ±25–55°C | `max(0, abs(offset) - 12) / 50` |
| B — Cooling rate | 9°C/min target, offset normally distributed (SD 0.5) | Offset ±2.5–5°C/min | `max(0, abs(offset) - 1.5) / 4` |
| C — Machine wear | Effective tool flank wear 0.07 + 0.08 × maintenance-age fraction, with SD 0.015 mm | 0.24–0.48 mm | `max(0, wear - 0.18) / 0.25` |
| D — Material quality | Sulfur content 0.014–0.024 mass % | Sulfur 0.039–0.065 mass % | `max(0, sulfur - 0.028) / 0.035` |
| E — Assembly deviation | 24 N·m target, offset normally distributed (SD 0.65 N·m) | Offset ±2.5–6 N·m | `max(0, abs(offset) - 1.5) / 5` |
| F — Multiple factors | Same nominal distributions | Random choice of 2 or 3 distinct factors | Combination of the selected physical stresses |

Measurements are sampled evenly within the middle 70% of the corresponding run.

- Furnace temperature reflects the latent offset with sensor noise (SD 2.2°C).
- Cooling temperature decreases approximately linearly from the furnace condition at the
  simulated cooling rate. Rate, temperature and coolant flow have separate measurement noise.
- CNC vibration is approximately `1 + 7.5 × effective tool wear` mm/s plus sensor noise.
  Nominal wear increases with runs since servicing. Planted wear represents an excessive
  tooling condition for that operation.
- Measured incoming sulfur has SD 0.0012 mass % noise. Carbon concentration and hardness
  provide ordinary incoming-lot variability.
- Assembly torque reflects the latent offset. Joint gap grows with absolute torque deviation.
- The inspection hardness and dimensional measurements incorporate several latent
  conditions with noise. Defect counts are sampled independently from the physical risk model.

Let `s_i` be the five nonnegative stresses, `S = sum(s_i)`, and `M = max(s_i)`.
The per-unit nonconformance probability is:

```text
p = min(0.30, 0.020 × (S + 0.35 × (S - M)))
defective_units ~ Binomial(batch_quantity, p)
```

The largest stress contributes directly and simultaneous additional stresses increase risk.
A batch fails inspection if at least one unit is nonconforming. Planted scenarios can pass
inspection because the outcomes are stochastic. Normal batches occasionally exceed the safe
tolerances through ordinary variation. The formula is a fictional simulation model.

### Negative controls

Negative controls are simulated within the safe physical tolerances, yielding zero latent
defect probability. Each control also receives a transient perturbation at one randomly
selected sample of a randomly selected monitored channel: furnace ±55°C, cooling rate
+5.5°C/min, tool wear +0.34 mm with vibration +2.55 mm/s, or assembly torque ±7 N·m.
The perturbation affects the observation only. This creates unusual readings in
defect-free runs and tests whether a future investigation method can distinguish isolated
sensor artifacts from sustained harmful process deviations.

## Data contracts and evaluation boundaries

```mermaid
flowchart LR
    Lot["Material lot"] --> Batch["Production batch"]
    Batch --> Runs["Six production runs"]
    Machine["Machine"] --> Runs
    Machine --> Maintenance["Maintenance history"]
    Runs --> Furnace["Furnace observations"]
    Runs --> Cooling["Cooling observations"]
    Runs --> CNC["Vibration / wear observations"]
    Runs --> Assembly["Assembly observations"]
    Runs --> Quality["Final inspection"]
    Batch -. Evaluation join .-> Truth["Separate simulation ground truth"]
```

Every table is exported in UTF-8 CSV and JSON array formats. Natural identifiers are stable
primary keys, and the data dictionary specifies foreign keys. Timestamps use second-precision
ISO 8601 UTC. Ground-truth arrays are JSON-encoded in CSV cells, and a missing artifact
channel is an empty CSV cell or JSON null. The validator checks uniqueness, references,
stage order, equipment occupancy, maintenance cadence, measurement times, material allocation,
inspection counts, and truth consistency before publishing files.

| File or directory | Purpose |
| --- | --- |
| `observations/material_lots.*` | Lot receipt, mass, composition and hardness |
| `observations/machines.*` | Equipment inventory |
| `observations/production_batches.*` | Batch quantities, material links and release/completion times |
| `observations/production_runs.*` | Six linked production stages and operation timestamps |
| `observations/furnace_temperature_logs.*` | Temperature and setpoint |
| `observations/cooling_measurements.*` | Cooling rate, temperature and coolant flow |
| `observations/machine_vibration_wear.*` | Tool wear, vibration and spindle speed |
| `observations/assembly_measurements.*` | Torque, target and joint gap |
| `observations/maintenance_history.*` | Commissioning and preventive service records |
| `observations/inspection_results.*` | Measured quality and observed defects |
| `ground_truth/batch_truth.*` | Scenario, planted factors, latent stresses, artifact channel and simulated risk |
| `ground_truth/summary.json` | Aggregate evaluation scenario counts |
| `metadata.json` | Configuration, dataset identity, observed statistics and SHA-256 hashes |
| `data_dictionary.json` | Field-level types, units, key references and source systems |

For future inference, read the observation tables only. Scenario identifiers, planted
factors, artifact channels, latent conditions, and simulated probabilities are restricted to
`ground_truth/`. Join keys identify records and should serve only as relational keys.
Inspection outcomes and defective counts are observed evaluation targets or investigation
anchors and should be excluded from pre-inspection prediction features. Evaluate future
predictions against ground truth after predictions are produced.

## Verified default dataset

The delivered `data/demo/` contains 58,706 manufacturing observation rows and 2,400
ground-truth rows. Its 2,400 batches span January 1 to February 20, 2025 UTC, and all 24
manifest file checksums were verified. See [implementation status](../IMPLEMENTATION_STATUS.md)
for measured coverage and tests.
