# Kaggle: dataset, training and model storage

The Kaggle CLI is the transport for three private artifacts:

| Artifact | Kaggle type | Produced by |
| --- | --- | --- |
| `examguard-synthetic-fusion-rows` | Dataset | `python -m app.training.export` |
| `examguard-fusion-models` | Dataset | `python -m app.training.train` |
| `examguard-train-fusion` | Notebook | `kaggle/notebooks/train_fusion.ipynb` |

All three are created private. Nothing here changes the runtime score unless you set
`USE_LEARNED_FUSION=true` and place the artifacts in `ai/models`.

Published under `kaveeshaoshadi003` (2026-11-07):

- https://www.kaggle.com/datasets/kaveeshaoshadi003/examguard-synthetic-fusion-rows
- https://www.kaggle.com/datasets/kaveeshaoshadi003/examguard-fusion-models
- https://www.kaggle.com/code/kaveeshaoshadi003/examguard-train-fusion

The notebook starts from the dataset's `code.tar.gz` snapshot, installs the pinned research
requirements and their base requirements, verifies row checksums, trains both kinds, records a
local MLflow run, and writes a checksummed bundle to `/kaggle/working/models`. Download the
complete directory with `kaggle kernels output`; never copy a `.joblib` file without its metadata,
split manifest, metrics, provenance, environment record, full environment lock, model card, and
`bundle.json`.

Only synthetic regression artifacts and appropriately licensed public benchmarks may use Kaggle.
Real student answers, browsing events, reviewer labels, pilot data, and credentials must never be
uploaded. The production synthetic namespace is separate from public-experimental benchmarks.

## Credentials

Rotate any token that has been pasted into chat, source control, logs, or notebooks. Create a new
Kaggle API token at <https://www.kaggle.com/settings/api> and save it outside the repo:

```bash
# option 1: token file
mkdir -p ~/.kaggle && printf '%s\n' "$TOKEN" > ~/.kaggle/access_token

# option 2: environment
export KAGGLE_API_TOKEN=...
```

The repository never reads the credential directly; `app.training.kaggle_publish` shells out to the
`kaggle` CLI, which handles authentication. Never commit `~/.kaggle`, `kaggle.json` or a token.

## Commands

```bash
cd ai
python -m pip install -r requirements-research.txt

# 1. generate rows
python -m app.training.export --out data --pair-cohorts 150 --incident-cohorts 150

# 2. stage + upload the dataset (private; creates or versions automatically)
python -m app.training.kaggle_publish dataset --data data \
  --message "150 synthetic cohorts, seed 7"

# 3. push the training notebook (internet is enabled only to install pinned requirements)
python -m app.training.kaggle_publish notebook \
  --dataset <owner>/examguard-synthetic-fusion-rows

# 4. after downloading the complete bundle into ai/models, verify and version it
python -m app.research.tracking verify models
python -m app.training.kaggle_publish models --models models \
  --message "synthetic regression bundle; see metrics.json"
```

`python -m app.training.kaggle_publish whoami` prints the authenticated account without printing
the token.

## What the uploaded dataset contains

```
pairs.jsonl                 pair feature rows, including explicit unscorable units
incidents.jsonl             incident feature rows, including clean and unscorable units
manifest.json               generator, stable dataset version, counts, SHA-256 per file
research-manifest.json      consent/use class, licence, feature/config hashes, coverage counts
requirements.txt            exact runtime and model dependency pins
requirements-research.txt   exact tracking and Kaggle CLI pins, including the base requirements
code.tar.gz                 snapshot of the analysis package used to train
dataset-metadata.json       Kaggle metadata (private)
```

Shipping the code snapshot avoids a Git clone. Kaggle internet access is used only to install the
pinned requirements. Regenerate the dataset whenever feature code changes, otherwise rows and
training code drift apart.

## Local experiment tracking

`--track` in the research benchmark runner uses MLflow with a local file store under `ai/mlruns`.
Log only parameters, dependency versions, dataset/split hashes, aggregate metrics, and verified
artifact bundles. Raw answer text, activity events, reviewer comments, credentials, and tokens are
not valid tracking data.

```bash
cd ai
export MLFLOW_ALLOW_FILE_STORE=true
mlflow ui --backend-store-uri file:./mlruns
```

MLflow 3.18 requires this explicit opt-in for its local filesystem backend. The tracking helper
sets it automatically for benchmark runs.

## External research benchmarks

`kaggle/notebooks/external_benchmarks.ipynb` (`examguard-external-benchmarks`, private, CPU by
default) runs every benchmark-only study in one session against the hash-verified code snapshot
`examguard-research-code`:

| Study | Runner |
| --- | --- |
| PAWS | `python -m app.research.run_benchmark --dataset paws` |
| PAWS-X, MiniLM and multilingual encoder | `python -m app.research.run_benchmark --dataset paws-x --download` |
| SemEval-2013 Task 7 reference agreement | `python -m app.research.run_benchmark --dataset semeval-sag` |
| Null workload + injected copies | `python -m app.research.null_workload` |
| Gutenberg authorship verification | `python -m app.research.authorship_benchmark` |

```bash
cd ai
# 1. upload the code snapshot (private; file-level SHA-256 manifest)
python -m app.training.kaggle_publish benchmark-code --message "<what changed>"
# 2. push and run the combined notebook (add --gpu to request a GPU)
python -m app.training.kaggle_publish external-notebook   --code-dataset <owner>/examguard-research-code
# 3. download and verify every bundle before quoting a number
kaggle kernels output <owner>/examguard-external-benchmarks -p ../research-runs/<date>
python -m app.research.tracking verify ../research-runs/<date>/reports/<study>
```

Kaggle unpacks uploaded `.tar.gz` files, so the notebook copies `code/app` when the archive is
absent and verifies every file against `code-manifest.json` either way. PAWS-X is fetched inside
the notebook from a pinned Hugging Face revision and checked against per-file SHA-256 values.

## Public benchmark boundary

- PAWS (`thedevastator/the-paws-dataset-for-paraphrase-identification`) is a CC0 paraphrase
  benchmark. It can evaluate lexical/semantic sentence-pair ranking, not exam misconduct.
- SemEval 2013 Task 7 (`uppulurimadhuri/semeval2013-task-7-sag`) is DbCL-1.0. The owner approved
  private benchmark-only use on 2026-12-04 (aggregate metrics, attribution, no redistribution);
  see `docs/DATASET_CARDS.md`.
- PAWS-X (pinned Hugging Face revision) and Project Gutenberg passages (CC0) are benchmark-only.
- Public benchmark models, metrics, and bundles use a separate output namespace and never
  overwrite `pair_fusion.joblib` or `incident_fusion.joblib`.
