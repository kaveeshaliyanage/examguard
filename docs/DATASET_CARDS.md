# Dataset cards

Every dataset ExamGuard research touches, what it may support, and what it may not. Hashes are
enforced in code: a file whose SHA-256 differs from the pinned value is rejected before any
metric is computed. None of these datasets contains exam-misconduct labels.

| Dataset | Licence | Role | Adapter |
| --- | --- | --- | --- |
| Synthetic cohorts | Project-generated | Regression / pipeline correctness; production fusion training | `app.training.export`, `app.training.authorship_export` |
| PAWS | CC0-1.0 | Paraphrase-ranking benchmark | `app.research.adapters.paws` |
| PAWS-X | PAWS-X terms (free use, acknowledge Google) | Per-language ranking benchmark | `app.research.adapters.pawsx` |
| SemEval-2013 Task 7 (SciEntsBank) | DbCL-1.0 (Kaggle copy); owner-approved benchmark use | Reference agreement; null workload and injected-copy study | `app.research.adapters.semeval`, `app.research.null_workload` |
| Project Gutenberg passages | CC0-1.0 | Author-disjoint authorship verification | `app.research.authorship_benchmark` |

## Synthetic cohorts

- **Source:** `app.evaluation.synthetic` generators; published privately to Kaggle as
  `examguard-synthetic-fusion-rows`.
- **Use:** pipeline correctness, determinism, feature parity, cap enforcement; the production
  fusion and authorship models are trained on it.
- **Not for:** any claim of real-world accuracy. High synthetic metrics show the wiring works.
- **Versioning:** dataset version is the canonical SHA-256 of the rows; split membership is
  written to `*.splits.json` and checked before evaluation.

## PAWS (Paraphrase Adversaries from Word Scrambling)

- **Source:** Kaggle `thedevastator/the-paws-dataset-for-paraphrase-identification`
  (Zhang, Baldridge and He, 2019).
- **Files and hashes:** `labeled_final_train.csv` `66b12302…`, `labeled_final_validation.csv`
  `97c5ffe6…`, `labeled_final_test.csv` `0cb04c86…` (full values in the adapter).
- **Size:** 65,401 rows in official train/validation/test splits.
- **Exclusions:** short sentences (< 8 characters), conflicting duplicate labels, exact pairs or
  shared sentences crossing splits. All counted in each bundle's `metrics.json`.
- **Use:** whether lexical, semantic and learned similarity rank paraphrases above
  non-paraphrases. PAWS is adversarial: many negatives share almost all words, so it stresses
  lexical similarity deliberately.
- **Not for:** plagiarism, copying or misconduct claims.

## PAWS-X

- **Source:** Hugging Face `google-research-datasets/paws-x` at revision
  `4cd8187c404bda33cb1f62b49b001115862acf37` (Yang et al., 2019). The original Google Cloud
  bucket now refuses downloads (HTTP 403), so the pinned Hugging Face revision is the source of
  record. All 21 parquet files are pinned by their LFS SHA-256.
- **Languages:** de, en, es, fr, ja, ko, zh. Validation and test (2,000 pairs each per language)
  are human translations of PAWS-Wiki; training data is machine-translated.
- **Protocol:** lexical IDF and logistic baselines per language from that language's training
  split (logistic on a deterministic 10,000-pair sample); thresholds from validation; test once.
  A pooled run reports one global queue with a language subgroup breakdown.
- **Use:** the "subgroup by language" question for the similarity features, and whether a
  multilingual encoder changes the picture.
- **Not for:** claims about students who write in these languages. Translation artefacts and
  Wikipedia sentences differ from exam answers.
- **Attribution:** data source Google LLC.

## SemEval-2013 Task 7 (SciEntsBank)

- **Source:** Kaggle `uppulurimadhuri/semeval2013-task-7-sag` (licence DbCL-1.0); upstream
  SemEval-2013 Task 7 (Dzikovska et al., 2013) and the SciEntsBank corpus (Nielsen, Ward and
  Martin, 2008).
- **Licence decision:** the project owner approved private, benchmark-only use on 2026-12-04:
  aggregate metrics only, attribution, no redistribution. Recorded in
  `app.research.provenance.REVIEWED_BENCHMARK_LICENSES`.
- **Files:** `Training_data.csv` (4,969), `Test_unseen_answers.csv` (540),
  `Test_unseen_questions.csv` (733), `Test_unseen_domains.csv` (4,562). Hashes pinned.
- **Labels:** five categories (correct, partially correct/incomplete, contradictory, irrelevant,
  non-domain). Binary mapping: correct = 1.
- **Splits:** official tests kept; validation = 20% of whole training questions by seeded hash.
  Unseen-questions and unseen-domains are checked to share no questions (and, for domains, no
  modules) with training.
- **Cohort reconstruction (null workload):** student-answer IDs encode
  `module.question.student.n`; students of one module form a pseudo-exam. That the same student
  number means the same student across questions, and that answers were written independently,
  are presumptions, not verified facts.
- **Use:** whether similarity tracks meaning on real short answers (hard negatives); how many
  production pair findings independent answers trigger; recall on injected copies.
- **Not for:** misconduct prevalence, copying detection accuracy, or claims about the students.

## Project Gutenberg authorship passages

- **Source:** Kaggle `trixienkomo2/project-gutenberg-authorship-attribution-datasets` (CC0),
  file `author_passages.csv` SHA-256 `808c4d52…`.
- **Size:** 14,312 passages of 250 words, 8 authors, 87 books.
- **Protocol:** leave-two-authors-out folds; positives are same author / different book;
  book-disjoint train and validation pairs; truncation to 250, 120 and 60 words. The file's own
  `split` column is passage-random and is ignored. Author names are pseudonymised in reports.
- **Use:** whether ExamGuard's style features carry author signal for unseen authors, and how
  quickly it decays with length.
- **Not for:** student authorship, contract cheating, or AI-generated-text claims. Eight
  19th-century novelists are not a student population. Revision features are excluded because
  literary passages have no drafting history.

## Rejected or deferred

- **OULAD:** learning-analytics logs; no misconduct or browsing-policy labels. Usable at most for
  coverage engineering, never for incident validity.
- **Generic "cheating" video/image datasets:** different modality; ExamGuard collects no webcam
  or screen data by design.
- **Hippocorpus:** deferred pending licence and sensitive-content review.
- **PAN plagiarism corpora:** candidate for future passage-reuse evaluation; licence review
  needed before use.
