# Phase 4 — Machine learning and anomaly detection

FactoryTrace AI uses the ingested NovaForge synthetic observations to evaluate a transparent
range-check baseline, five stage-specific Isolation Forest models, and a Random Forest
defect-risk classifier. The measured results in this document come from an actual trained
bundle and its untouched chronological test partition.

## Train and activate models

After setup and demo ingestion, run the offline training CLI from the project root:

```powershell
uv run --project backend --locked python -m app.ml train --seed 42 --test-fraction 0.20
```

Optional arguments include `--contamination`, `--isolation-trees`,
`--random-forest-trees`, `--risk-threshold`, `--latency-samples`, `--model-dir`,
`--truth-file`, and `--without-truth`. The defaults use seed 42, 100 trees per Isolation
Forest, contamination 0.12, 160 Random Forest trees, risk threshold 0.50, and 32 timed
holdout samples. Random Forest uses maximum depth 10, minimum leaf size 4, and
`balanced_subsample` class weights. Both use one worker for reproducible fitting.

The default model directory is `data/runtime/models/`. Set `FACTORYTRACE_MODEL_DIR` to
configure the artifact directory used by the API. The CLI creates a uniquely named
immutable bundle and atomically updates `active.json` after writing its files.

| Artifact file | Purpose |
| --- | --- |
| `metadata.json` | Training configuration, seed, model version, dataset fingerprint, feature schema, operating ranges, library versions, holdout summary and hashes |
| `models.joblib` | Fitted preprocessing pipelines, five Isolation Forest models, Random Forest, and training feature medians |
| `split.json` | Individual train, held-out and purged batch/lot codes, prediction times, inspection times and observed labels |
| `evaluation.json` | Measured classification metrics, stage metrics, negative-control metrics and scoring latency |
| `active.json` | Pointer to the active version directory |

Artifacts are local trusted training outputs. The registry checks the version, schema,
library compatibility, model identity and SHA-256 hashes before loading. The artifact
files are ignored runtime data and persist with the local database. A new database
installation needs demo ingestion and training. The CLI will fail clearly if there are
insufficient eligible labeled records. Offline training can use `--without-truth` if
ground-truth evaluation files are unavailable.

## Prediction point and leakage prevention

The supervised prediction is produced at the completion of the first consecutive
production chain through assembly (stages 1-5). For each stage, the extractor selects the
earliest eligible completed event after the preceding stage and aggregates observations
only within that event's start and completion time. The first stage 6 process start is
used solely as a consistency boundary to exclude later rework. Inspection measurements,
inspection outcomes and batch completion timestamps never enter feature extraction.

Material measurements must be available at raw-material reception. Sensor comparisons
use the target from the same original source observation and timestamp. Earlier
`as_of` requests may score a completed stage prefix, while defect risk requires the
complete observed stages 1-5. Later requests keep the original pre-inspection milestone.
Stage 6 is the quality-inspection outcome stage and is excluded from predictive features.

The classifier label is the first observed pass/fail inspection following assembly
completion. Inspection labels are fetched separately from features. Inconclusive
or prematurely inspected records and incomplete feature chains are excluded from
supervised training. Material lot codes, batch codes, process event IDs, timestamps,
and source record IDs serve as join, time-control and evaluation keys only.

The held-out partition comprises the latest 20% of eligible predictions. Earlier batches
sharing **any** material lot with the holdout are purged, as are earlier examples whose
inspection label was unavailable before the holdout start. Preprocessing and model
fitting see only the retained training rows. The held-out data never determines
imputation, scaling, model fitting, contamination, or classification threshold.

Ground-truth files are read separately only after held-out predictions and latency
measurements have been produced. Their planted factors and sensor artifact channels
are used for supplemental stage-anomaly evaluation and negative-control analysis.
The simulation truth is never used for fitting, model selection, splitting or inference.

## Features, scores, and explanations

There are 32 stage features plus the pre-inspection batch order quantity for the
supervised classifier. The full feature names and descriptions are persisted in the
artifact metadata. Key stage-specific measurements and ranges are:

| Stage | Multi-variable features | Fixed threshold ranges |
| --- | --- | --- |
| Raw material reception | Sulfur, carbon, incoming hardness | Sulfur 0–0.028 mass %, carbon 0.36–0.44 mass %, hardness 160–200 HB |
| Furnace | Temperature, target, signed/absolute offset median and peak, deviation variability and outlier fraction | Peak absolute setpoint deviation 0–12°C |
| Cooling | Rate median, peak deviation, variability, outlier fraction, flow, temperature and temperature-derived cooling slope | Peak absolute offset from 9°C/min 0–1.5°C/min |
| CNC machining | Wear median, peak, variability and outlier fraction, vibration median/peak, spindle speed | Peak wear 0–0.18 mm and peak vibration 0–2.35 mm/s |
| Assembly | Torque and recorded target, signed/absolute deviation median and peak, variability, outlier fraction and joint gap | Peak absolute target deviation 0–1.5 N·m |

The material carbon and hardness bands are engineering heuristics derived from the
synthetic nominal distributions. The remaining ranges use the documented simulation
process tolerances. The numeric baseline deviation for observed value `x` and allowed
range `[L, U]` is `max(0, L-x, x-U)/(U-L)`. The stage score is the largest observed
range deviation. Any positive stage score marks a baseline anomaly. Missing range
values are omitted from baseline scoring, and a stage with no observed range
measurements reports an unavailable threshold score.

Each Isolation Forest is fit independently on its stage feature vector using a
training-median imputer with missing indicators, StandardScaler, and Isolation Forest.
A positive score (`-decision_function`) places a stage in the model's learned
outlier region. The batch-level anomaly proxy flags the batch if any completed stage
is flagged. A stage lacking observed features has no Isolation Forest score.

Random Forest receives all 33 numeric features using train-only median imputation with
missing indicators. Its class-weighted positive-class probability is a risk estimate
in [0, 1] and is compared with the fixed decision threshold 0.50.

For fitted-model explanations, each feature is replaced individually by its training
median. The contribution is the original score minus the output in the resulting
counterfactual vector. Responses provide the observed value, replacement median,
replacement score and signed difference. Interpret the deltas independently because
features can be correlated. Baseline responses include actual observed values, upper
and lower bounds, and normalized deviations. Stage responses retain source-record IDs
for their underlying observations.

## Actual default held-out evaluation

The default database contained 2,400 eligible batches. The training run used
`d28cebcd8c4ef0297ad4f5317ca87fc7313a5c9d5a93d26be612250968296f95`
as the SHA-256 dataset fingerprint of the sorted feature and observed-inspection records.
The first held-out prediction was **2025-02-10 12:18:45 UTC**.

| Partition | Batches | Observed defects | Unique material lots |
| --- | ---: | ---: | ---: |
| Training | 954 | 226 | 239 |
| Held out | 480 | 111 | 362 |
| Purged | 966 | 228 | 362 |

The train and held-out material-lot sets have zero overlap, and every retained
training inspection preceded the earliest held-out prediction.
An independent retraining run reproduced the same model and dataset fingerprints,
all 480 held-out Random Forest probabilities, and all 2,400 held-out stage anomaly
scores exactly, using the saved training configuration.

### Common target — observed defective batch

Both anomaly methods are evaluated as binary defect proxies for comparison with
Random Forest, using the common observed-inspection target. Stage-level anomaly
metrics are evaluated separately below.

| Method | Precision | Recall | F1 | False-positive rate | TN / FP / FN / TP | Median inference (ms) | P95 (ms) |
| --- | ---: | ---: | ---: | ---: | --- | ---: | ---: |
| Threshold baseline | 44.76% | 100.00% | 0.6184 | 37.13% | 232 / 137 / 0 / 111 | 0.0115 | 0.0125 |
| Isolation Forest | 50.92% | 100.00% | 0.6748 | 29.00% | 262 / 107 / 0 / 111 | 41.6859 | 75.3484 |
| Random Forest | 81.54% | 95.50% | 0.8797 | 6.50% | 345 / 24 / 5 / 106 | 9.9167 | 13.7221 |

The confusion matrix convention is `[[TN, FP], [FN, TP]]`. Precision, recall, F1 and
false-positive rate were computed from the actual 480 held-out inspection labels.
Latency is measured with a high-resolution timer on 32 deterministic held-out
single-batch scoring samples, after warm-up. Feature/database extraction, model
loading, API transport and feature-contribution explanations are excluded from
these measurements.

### Stage perturbation detection

The separate ground-truth file matched all 480 held-out batches. The evaluation
target for each stage is a planted physical perturbation or a planted sensor artifact
at that stage. Neither target participated in fitting.

| Stage | Positive stage labels | Threshold F1 | Isolation Forest F1 |
| --- | ---: | ---: | ---: |
| Raw material reception | 30 | 0.9836 | 0.6905 |
| Furnace | 42 | 0.7500 | 0.9130 |
| Cooling | 38 | 0.9383 | 0.8261 |
| CNC machining | 48 | 0.7328 | 0.9057 |
| Assembly | 47 | 0.7231 | 0.9592 |

The 43 held-out negative controls all passed inspection. Their deliberate sensor
perturbations were flagged by both threshold and Isolation Forest batch anomaly
proxies (43/43 each). Random Forest classified all 43 as passing (0/43 positive
predictions). These are measured synthetic-holdout results. A zero-denominator
precision, recall or F1 is reported as zero; false-positive rate is null if there
are no actual negatives.

The complete measured [evaluation API response](examples/ml-evaluation.json) includes
precision, recall, F1, false-positive rate, confusion matrices and latency values,
including the five per-stage comparisons and negative-control slice.

## APIs and real held-out demonstrations

| Endpoint | Behavior |
| --- | --- |
| `GET /api/anomalies/{batch_id}` | Scores available completed pre-inspection stages, with baseline ranges, Isolation Forest scores, features, source IDs and contributions |
| `GET /api/defect-risk/{batch_id}` | Predicts defective-batch risk at assembly completion, with class decision and feature contributions |
| `GET /api/evaluation/metrics` | Returns the immutable active bundle's configuration, dataset version, split and measured evaluation |

Anomaly and risk requests accept a batch code or numeric ID and optional `as_of`
UTC/offset date-time. They report the actual prediction timestamp, model and dataset
versions, and completion state. An unknown batch responds 404, missing/incomplete
required production observations respond 409, and an unavailable/incompatible
active artifact responds 503. Interactive OpenAPI contracts are available at
`/docs`.

Examples verified against the actual held-out batches in the local database:

| Batch | Prediction UTC | Inspection UTC | Observed defect | RF risk | Threshold flag | IF flag |
| --- | --- | --- | --- | ---: | --- | --- |
| `BAT-e3ab4c8ab4c6535985cc71874b4d04d0` | Feb 10 17:27:33 | Feb 10 17:53:33 | Yes | 0.9128 | Yes | Yes |
| `BAT-4b47e02cab465a388ca1ca269cf055c8` (negative control) | Feb 10 16:35:31 | Feb 10 16:59:31 | No | 0.1219 | Yes | Yes |

The first batch's largest observed risk contribution was median CNC vibration,
4.266 mm/s versus the training median 1.852 mm/s. Replacing that feature with the
training median changed the model output from 0.9128 to 0.5793, a signed difference
of +0.3336.

```powershell
curl.exe "http://127.0.0.1:8000/api/anomalies/BAT-e3ab4c8ab4c6535985cc71874b4d04d0"
curl.exe "http://127.0.0.1:8000/api/defect-risk/BAT-4b47e02cab465a388ca1ca269cf055c8"
curl.exe "http://127.0.0.1:8000/api/evaluation/metrics"
```

The active artifact was trained on the synthetic dataset in the existing local database.
Its measured results describe that dataset and split. Calibration, evaluation against
external factory observations, and root-cause investigation models are future work.
