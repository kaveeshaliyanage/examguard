# Research model card: ExamGuard review-priority models

Status: **evidence from synthetic cohorts and public benchmarks only.** No real exam cohort has
been collected; the consented pilot in [RESEARCH_PROTOCOL.md](RESEARCH_PROTOCOL.md) is blocked
until ethics approval and the other collection gates are met.

Every number below comes from a checksummed bundle (`python -m app.research.tracking verify
<dir>`). Bundle digests are listed in [Artefacts](#artefacts).

## 1. What the models do

ExamGuard produces a **review priority** from 0 to 100 for candidate pairs (answer similarity),
activity incidents (domain-only browsing against exam rules) and authorship signals. Priorities
order a human review queue.

- Priorities are **not probabilities of misconduct** and are never shown as such.
- Policy caps apply after fusion. Pairs with incomplete evidence are capped at 35, low-coverage
  incidents at 45 and unclassified-only incidents at 40. Capped priorities are therefore not
  calibrated probabilities either.
- Production fusion is a transparent weighted rule (`rules-1.0`) unless
  `USE_LEARNED_FUSION=true` and a verified bundle is present. The learned bundle is then reported
  as `learned-<12 hex>`, and every analysis run stores its `modelBundleSha256`.

## 2. Intended and prohibited use

| Intended | Prohibited |
| --- | --- |
| Ordering a human review queue | Automatic sanctions, grade changes, or accusations |
| Showing reviewers the observations behind an item | Displaying a "cheating probability" |
| Shadow-mode research under the approved protocol | Using stylometry alone as grounds for action |
| | Any claim of real-world detection accuracy from the results below |

## 3. Training data

The production fusion models are trained **only on simulator cohorts** (`examguard-simulator`,
CC0). External corpora are benchmark-only: `app.training.train` refuses non-synthetic rows, and
`ensure_kaggle_allowed` refuses consented-pilot or mock-study data. Splits hold out whole
cohorts. Thresholds come from validation cohorts, and test cohorts are scored once.

## 4. Explanations

For a learned model (calibrated logistic regression, `ensemble=False`), each finding carries
`explanation.method = "EXACT_LOG_ODDS"`. The per-feature contributions plus the baseline
reconstruct the calibrated log-odds exactly (`app.explain`; tested to 1e-9). When a policy cap
changed the score, the explanation says so (`policyCap`). Rule weights are no longer shown as
reasons for a learned score: evidence weights are 0 when the score came from the learned model.
Legacy averaged models are not explained; they report the explanation as unavailable.

## 5. Results

### 5.1 Rules vs logistic fusion vs baselines (synthetic, held-out cohorts)

`python -m app.research.synthetic_compare` on 150 pair and 150 incident simulator cohorts. All
scores are post-cap. Logistic fusion is fitted on training cohorts only. The test set is 23 held-out
cohorts of each kind. Minimum priorities are the defaults (pairs 45, incidents 10).

| Pair method | AP | ROC AUC | Recall at 5 per exam | False alarms per exam at 5 | Findings per exam at min priority | Precision under policy |
| --- | --- | --- | --- | --- | --- | --- |
| Rule fusion | 0.759 | 0.939 | 0.707 | 2.70 | 3.1 | 0.732 |
| Logistic fusion | 0.805 | 0.964 | 0.733 | 2.61 | 2.3 | 0.865 |
| Lexical only | 0.621 | 0.906 | 0.587 | 3.09 | 1.5 | 0.886 |
| Random | 0.061 | 0.504 | 0.107 | 4.65 | 31.1 | 0.054 |

The incident simulator now includes hard cases where the reference standard (the instructed
condition, as in Stage A of the protocol) and the observable evidence disagree:
- misuse of a site the rule list does not name (seen only as an unclassified visit);
- monitoring that stops before an unrecorded prohibited visit;
- benign unclassified visits followed by an answer change.

An earlier simulator version made the "prohibited visit" feature identical to the label, so every
method scored AP 1.0.

| Incident method | AP | ROC AUC | Recall at 5 per exam | False alarms per exam at 5 | Findings per exam at min priority | Precision under policy |
| --- | --- | --- | --- | --- | --- | --- |
| Rule fusion | 0.736 | 0.751 | 0.671 | 2.78 | 1.9 | 1.000 |
| Logistic fusion | 0.778 | 0.821 | 0.816 | 2.30 | 4.6 | 0.585 |
| Prohibited visit only | 0.717 | 0.789 | 0.763 | 2.48 | 1.9 | 1.000 |
| Random | 0.325 | 0.507 | 0.474 | 3.43 | 8.7 | 0.345 |

**Reading:** on simulator data, logistic fusion ranks better than rule fusion for both kinds. For
incidents it also queues low-coverage candidates, so it finds more of the hidden misuse at the cost
of lower precision under the policy. Rule fusion never flags what it cannot see. Simulator results
show the wiring works and how the methods differ under its assumptions; they say nothing about
real exams.

### 5.2 Similarity on real short answers (SemEval-2013 SciEntsBank)

Positive = the official `correct` label against the reference answer. The question is whether
similarity tracks meaning; this is not misconduct data. Thresholds come from validation questions.

| Official test | Lexical AP | Prevalence baseline AP | Lexical ROC AUC |
| --- | --- | --- | --- |
| Unseen answers | 0.669 | 0.435 | 0.742 |
| Unseen questions | 0.661 | 0.410 | 0.763 |
| Unseen domains (primary) | 0.709 | 0.424 | 0.756 |

**Failure mode:** at its validation threshold, lexical similarity accepts 46–56% of answers
labelled *contradictory*. Students who use the reference answer's words while saying the
opposite look similar. By subject, AP on unseen domains ranges from 0.51 to 0.80.

With the semantic encoder (`all-MiniLM-L6-v2`, Kaggle run), scored on the official tests:

| Method | AP, unseen questions | AP, unseen domains | Contradictory answers accepted (unseen domains) |
| --- | --- | --- | --- |
| Lexical | 0.661 | 0.709 | 46% |
| Semantic | 0.623 | 0.668 | 55% |
| Combined (0.5 / 0.5) | 0.657 | 0.711 | 49% |
| Logistic (lexical + semantic) | 0.664 | 0.715 | 44% |

**Finding:** on real short science answers, the general-purpose semantic encoder ranks worse than
lexical similarity and accepts *more* contradictory answers. Answers that are on topic look alike
to it whether or not they are correct. Adding semantics to lexical gains at most +0.006 AP. This
is the first external evidence on hypothesis H4 ("semantic adds value over lexical"), and on this
data it does not support H4.

### 5.3 Pair-finding workload on independent answers (null workload)

Real SciEntsBank answers grouped into 19 module pseudo-exams (53–311 candidates each). Every
production pair finding is treated as a false alarm, under the unverified presumption that the
answers were written independently. Synthetic copies are then injected into the same
background (5 per cohort). Timing evidence is absent. The first tables are without semantic
evidence (lexical, rare-term and cross-question features only; local run).

| `MIN_PAIR_PRIORITY` | False alarms per exam | Per 1,000 pairs | Recall, verbatim copies | Recall, lightly edited copies |
| --- | --- | --- | --- | --- |
| 20 (previous default) | 58.6 | 7.53 | 1.000 | 0.979 |
| 30 | 32.5 | 4.18 | 1.000 | 0.872 |
| **45 (default since this card)** | 2.84 | 0.37 | 0.842 | 0.660 |
| 55 | 0.21 | 0.03 | 0.842 | 0.532 |
| 75 | 0.00 | 0.00 | 0.032 | 0.000 |

With reviewers taking the top k pairs per exam (rule fusion), recall of injected copies is:

| Budget | Verbatim copies | Lightly edited copies |
| --- | --- | --- |
| 5 | 0.863 | 0.702 |
| 10 | 0.916 | 0.809 |
| 25 | 0.989 | 0.926 |

**Failure mode:** at the previous default (20), convergent short science answers produce tens of pair
findings per exam, and hundreds once semantic evidence is enabled (table below).
**Action taken:** the default minimum pair priority is now 45 (`MIN_PAIR_PRIORITY`). A pilot may
predeclare 45–55 (predeclared in the
protocol), or use a fixed per-exam budget, and accept the stated loss in recall for lightly
edited copies.

**With semantic evidence enabled** (`all-MiniLM-L6-v2`, as configured in production; Kaggle run),
the same background is far noisier:

| `MIN_PAIR_PRIORITY` | False alarms per exam | Per 1,000 pairs | Recall, verbatim copies | Recall, lightly edited copies |
| --- | --- | --- | --- | --- |
| 20 (previous default) | 225.4 | 28.98 | 1.000 | 1.000 |
| 30 | 57.9 | 7.44 | 1.000 | 1.000 |
| **45 (default since this card)** | 3.42 | 0.44 | 0.853 | 0.777 |
| 55 | 0.42 | 0.05 | 0.842 | 0.628 |
| 75 | 0.00 | 0.00 | 0.842 | 0.000 |

Semantic evidence raises recall of lightly edited copies at a fixed per-exam budget (top 10 per
exam: 0.915 with semantic vs 0.809 without). But on-topic independent answers look similar to the
encoder, so it roughly quadruples the false alarms at the previous default minimum priority (20). At
`MIN_PAIR_PRIORITY` 45, the semantic configuration keeps more edited-copy recall (0.777 vs 0.660)
for a similar false-alarm cost (3.4 vs 2.8 per exam).

### 5.4 Paraphrase ranking (PAWS, PAWS-X)

PAWS (English, adversarial word-scrambled pairs, official test split, Kaggle run):

| Method | AP | ROC AUC | Precision at top 5% |
| --- | --- | --- | --- |
| Lexical | 0.486 | 0.577 | 0.475 |
| Semantic (MiniLM) | 0.583 | 0.631 | 0.771 |
| Combined | 0.524 | 0.605 | 0.575 |
| Logistic (lexical + semantic) | 0.500 | 0.586 | 0.508 |
| Prevalence baseline | 0.441 | 0.500 | 0.432 |

**Finding:** PAWS negatives share almost every word with their pair, so lexical similarity is near
chance. Semantic similarity helps but stays weak. The logistic model, fitted on PAWS training
rows, weights lexical about 7.5 times as heavily as semantic (standardised coefficients 0.68 vs
0.09). It therefore stays close to the lexical result and below semantic alone on test: weights
learned on one split can be worse than the best single feature.
Paraphrase identification is not copy detection; this result shows only that lexical overlap
cannot separate "same words, different meaning".

PAWS-X (human-translated validation and test sets; Kaggle runs). Average precision on test by
language; the prevalence baseline is about 0.45–0.50:

| Language | Lexical | Semantic, English MiniLM | Semantic, multilingual MiniLM | Logistic (multilingual) |
| --- | --- | --- | --- | --- |
| de | 0.530 | 0.529 | 0.544 | 0.525 |
| en | 0.569 | 0.644 | 0.609 | 0.568 |
| es | 0.508 | 0.515 | 0.540 | 0.497 |
| fr | 0.539 | 0.557 | 0.568 | 0.529 |
| ja | 0.481 | 0.491 | 0.486 | 0.480 |
| ko | 0.494 | 0.505 | 0.496 | 0.492 |
| zh | 0.538 | 0.557 | 0.554 | 0.535 |
| Pooled queue | 0.515 | 0.529 | 0.533 | 0.518 |

**Finding:** on this adversarial task every method is close to the baseline in every language.
Japanese and Korean are the weakest (≤ 0.505, under 0.05 above prevalence). The multilingual
encoder helps German, Spanish and French slightly, but not Japanese, Korean or Chinese, and it is
worse than the English model on English. Similarity behaviour is not uniform across languages,
so any deployment with non-English answers needs its own language-specific evaluation.

### 5.5 Authorship style features (Project Gutenberg, author-disjoint)

The test authors are never seen in training. Pairs are balanced, so 0.5 is chance. Figures are
mean fold ROC AUC over 4 leave-two-authors-out folds.

| Passage length | Style distance | Style logistic | Character TF-IDF (content baseline) | Random |
| --- | --- | --- | --- | --- |
| 250 words | 0.573 | 0.555 | 0.620 | 0.507 |
| 120 words | 0.537 | 0.519 | 0.574 | 0.492 |
| 60 words | 0.524 | 0.507 | 0.538 | 0.511 |

**Failure mode:** at exam-answer length, ExamGuard's style features are near chance for unseen
authors. Authorship signals must stay low-weight observations and are never sufficient on their
own (labelling rule 6).

### 5.6 Study readiness (simulated rehearsal, not evidence)

`python -m app.research.rehearsal` runs the whole labelling, agreement and two-arm pilot analysis
with **simulated reviewers** on held-out simulator cohorts. Agreement is measured on a
stratified sample (300 units, equal per priority decile), as in the labelling protocol.

| Simulated reviewers | Cohen κ | Krippendorff α | Outcome |
| --- | --- | --- | --- |
| Right 92% of the time | 0.648 | 0.630 | Reported. Recall within 10 reviews per exam: ExamGuard queue 0.85, random order 0.49 |
| Right 60% of the time | 0.055 | 0.057 | Blocked by the agreement gate: no performance numbers are produced |

This shows only that the analysis chain works and that the gate blocks performance reporting when
reviewers disagree. Two planning lessons:
- Even 92%-accurate simulated reviewers barely clear κ 0.60, so reviewer training matters.
- Labelling every unit, instead of a stratified sample, pushes κ down because positives are rare
  (κ 0.50 at 92% accuracy).

The rehearsal also exposed and fixed a gate bug: the gate had been ignoring Krippendorff's α.

## 6. Subgroups

Subgroup reports cover language (PAWS-X), subject (SemEval), answer-length band, and question
type (synthetic). Cells below 20 units or 5 of either class are suppressed. No subgroup-specific
thresholds exist. On real data, subgroup fields must be voluntary and never inferred.

## 7. Known limitations

- No real exam cohort, no reviewer labels, and no inter-rater agreement yet. Every external
  result measures feature behaviour, not misconduct.
- The simulator's pair task favours the features it was built from, and its incident hard cases
  are only the three listed in 5.1.
- The null workload presumes independent writing and has no revision timing.
- English science answers dominate the real-answer evidence. PAWS-X covers seven languages but
  uses Wikipedia sentences.
- Learned fusion is trained on synthetic data. Its calibration holds only on the simulator, so
  probabilities are never shown to reviewers.

## 8. Artefacts

| Study | Bundle SHA-256 |
| --- | --- |
| Synthetic comparison (local, hard incidents, defaults 45/10) | `7db65bd083f01f6152ef59ac2d7003a06fe8a929c63d46c8e39b360213714f4d` |
| PAWS (Kaggle) | `4bfb969bd3b5fedf8adf1786860aa4ba7c95c6da56fd39c71bffeaacb77e26fd` |
| SemEval with semantic (Kaggle) | `dfab8207b6a9538553c5284e455d478dd1047047d0f3554a85364877706a3ddd` |
| PAWS-X, English MiniLM (Kaggle) | `81a58518685961875c6cc9c75984a08614c1ca82d2fb07095b6f5062d87e8e5a` |
| PAWS-X, multilingual MiniLM (Kaggle) | `f17162a673c69dd1b62a677a128fad74abbbe52194f3b38a45bf95cdc1271af4` |
| Null workload with semantic (Kaggle) | `7bf5ab4e3fee31ef11132485b88d570a6e265bded253507a0e185ba462147290` |
| Gutenberg (Kaggle, matches local results) | `d0ba17efc53d8466b890873b7919d1c93ed2d3460383a0d568ced22181831bf9` |
| Simulated rehearsal (local) | `971944f7116322e24c75fb51cd55be5ac892763a6648e916a7783d7962d79ded` |
| SemEval lexical (local) | `62071dc61c3a8194781cf9ffad5fe10640d1f3e746ee148b9be0207d62815dbc` |
| Null workload lexical (local) | `c7162be1c91fd176fa18597628b77daeb95c9f5622d3b377351d53d40300e7c1` |
| Gutenberg (local) | `c228115c8e54eb49bd2705ed1bb4c5716ab2dd31c1574e5e061510e74d1d3e8d` |

Kaggle runs used notebook `examguard-external-benchmarks` (version 2, CPU). The code was the
uploaded snapshot, checked file by file against its SHA-256 manifest. The bundles' `codeCommit`
field (`415a618`) names the base commit, which did not yet include these uncommitted changes, so
re-run after committing for exact reproducibility.
