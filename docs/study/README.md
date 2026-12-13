# Study kit

Everything needed to run the validation study in [RESEARCH_PROTOCOL.md](../RESEARCH_PROTOCOL.md),
except the people and the approvals. Nothing here contains real student data.

| Document or tool | Purpose | Who uses it |
| --- | --- | --- |
| [ETHICS_APPLICATION.md](ETHICS_APPLICATION.md) | Draft submission to the institutional ethics committee | Study lead |
| [DPIA.md](DPIA.md) | Draft Data Protection Impact Assessment | Study lead, data protection officer |
| [PARTICIPANT_INFORMATION.md](PARTICIPANT_INFORMATION.md) | Information sheet and consent form, Stage A and Stage B | Participants |
| [RUNBOOK.md](RUNBOOK.md) | Step-by-step procedure, with the commands for each step | Study team |
| [LABELLING_PROTOCOL.md](../LABELLING_PROTOCOL.md) | Label manual (codebook v1.0) | Reviewers |
| `python -m app.research.calibration_set` | 30-unit reviewer training set, answer sheet, reference key, scoring | Study lead, reviewers |
| `python -m app.research.mock_study` | Stage A concealed allocation and instruction cards | Study lead only |
| `python -m app.research.rehearsal` | **Simulated** dry run of labelling, agreement and the pilot report | Study team |
| `app.research.agreement`, `app.research.pilot` | Agreement statistics, agreement gate, two-arm pilot report | Analyst |

Protocol decisions (lawful basis, retention, response times, key custody, no automatic
termination) are already filled in. The remaining `[bracketed]` fields are institution-specific and
only the study team can supply them: applicant, supervisor and institution names; the DPO and the
date they were consulted; the course or department to recruit from; Stage A/B dates and the
analysis-lock date; the approved storage location; and the study-lead and ethics-committee
contacts. In the consent form, keep only the stage (`Stage A` / `Stage B`) and the setting
(`practice exam` / `exam`) that apply.
The drafts are a starting point for the committee's own forms, not a substitute for them.
