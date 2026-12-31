# Worklog

```
Student:    Lê Thị Thanh Thúy
Student ID: 24110059
Group:      Capstone
Role:       Team Leader
Project:    Serverless Online Multiple-Choice Exam Platform
```

The assignment requires a weekly worklog recording each student's role and hours.

Hours are copied from the weekly reports.

---

## Week 1 — study the services, design the architecture, set up the foundation

Hours as in the submitted week 1 report.

| Task | Hours |
|---|---|
| Study the AWS services; design the architecture, data model and API | 2.0 |
| Source code of the five Lambda functions and the test suite | 2.0 |
| CloudFormation template, deployment and check scripts | 1.5 |
| Docker setup, running the tests, reviewing the results | 1.5 |
| Architecture diagram, technical documents, weekly report | 1.0 |
| **Week 1 total** | **8.0** |

---

## Week 2 — implement core features on AWS and test each component

Hours as in the submitted week 2 report.

| Date | Task | Hours | Status | Evidence |
|---|---|---|---|---|
| 2026-12-17 | Review the week 1 feedback; try GET and POST integrations on the lab | 1.0 | VERIFIED | `evidence/week2/get-experiment/` |
| 2026-12-17 | Validator rule 12, mutation runner and tests | 2.0 | VERIFIED | `evidence/week2/02-mutation-test.txt` |
| 2026-12-17 | Week 2 runner; deploy and test on the Learner Lab | 3.0 | VERIFIED | `evidence/week2/03-deploy.txt` to `06-component-state.txt` |
| 2026-12-17 | Load test with 200 users, fixes to the load tools, CloudWatch data | 2.5 | VERIFIED | `evidence/week2/load-u200/` |
| 2026-12-17 | Evidence and weekly report | 2.5 | COMPLETED | `evidence/week2/` |
| | **Week 2 total** | **11.0** | | |

## Week 3 — integration, security, monitoring, automation

Hours as in the week 3 report.

| Date | Task | Hours | Status | Evidence |
|---|---|---|---|---|
| 2026-12-23 | Route limits; 429 test rewritten to send in parallel | 1.5 | VERIFIED | commits `4088c13`, `566e0d3` |
| 2026-12-23 | Deploy to the Learner Lab, test, fix the disabled grading trigger and the checks `verify.sh` did not count | 2.0 | VERIFIED | commit `68072de`, `evidence/week3/02-verify.txt` |
| 2026-12-23 | Three sets of load tests with 200, 500 and 1,000 users; CloudWatch data, measured cost, Cost Explorer | 2.5 | VERIFIED | `evidence/week3/load/`, `evidence/week3/after/run2/`, `evidence/week3/after/`, commit `f2ca87d` |
| 2026-12-23, 24 | SNS e-mail and test alarm; an alarm had missed a crash: longer window, tested again | 0.5 | VERIFIED | commits `c61b632`, `6b8f403`, `evidence/week3/after/alarm-fix/` |
| 2026-12-23 | Check the raw data again; 429 when Lambda is full, 10 instances in total, faster start and grading; correct the load tools and the capacity model | 2.0 | VERIFIED | commits `b52f6b7`, `71250d9`, `29e6658`, `afba5e6`, `dac74a6`, `d7ffc9c`, `2ae824b`, `65ec12f`, `4196c9c` |
| 2026-12-24 | Evidence and weekly report | 1.5 | COMPLETED | `evidence/week3/` |
| | **Week 3 total** | **10.0** | | |

---

## Week 4 — overall testing, cost optimization, resource cleanup, report and demo

Hours as in the week 4 report.

| Date | Task | Hours | Status | Evidence |
|---|---|---|---|---|
| 2026-12-25 | Exam page; API faults found while building it | 2.0 | VERIFIED | commits `a564038`, `53937ce`, `b1faec9`, `4386387`, `f81351d`, `57d0b37` |
| 2026-12-28 | Delete everything, build it again from the repository, test it on the Learner Lab | 1.0 | VERIFIED | commits `f6e9264`, `40bb0c8`, `evidence/week4/00-cleanup.txt`, `evidence/week4/03-unit-tests.txt`, `evidence/week4/05-integration-tests.txt` |
| 2026-12-28 | Load test with 200 users, test alarm, complete bill of 23 December | 2.0 | VERIFIED | commits `11f364d`, `50fb174`, `evidence/week4/13-analysis.txt`, `evidence/week4/17-alarms.txt`, `evidence/week4/19-billing.txt` |
| 2026-12-28 | Trial exam, demo recording, final clean-up | 1.0 | VERIFIED | `evidence/week4/23-one-paper-alone.txt`, `evidence/week4/22-final-cleanup.txt`, `evidence/week4/screenshots/` |
| 2026-12-28 to 31 | Week 4 report, draft of the final report | 2.0 | COMPLETED | `evidence/week4/` |
| | **Week 4 total** | **8.0** | | |

---

## Hours summary

| Week | Hours | Minimum required |
|---|---|---|
| 1 | 8 | 8 |
| 2 | 11 | 8 |
| 3 | 10 | 8 |
| 4 | 8 | 8 |
| **Total** | **37** | **32** |
