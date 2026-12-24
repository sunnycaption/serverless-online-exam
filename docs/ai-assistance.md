# AI assistance declaration

**Student:** Lê Thị Thanh Thúy — **Student ID:** 24110059

The assignment permits LLM/AI tools for reference, code generation and
debugging, and requires a clear statement of which parts were AI-assisted, with
the student able to explain every configuration and piece of code at the oral
examination. This document is that statement.

---

## 1. Tool used

**Claude (Anthropic).** In week 1, one session on 2026-12-09 without access to AWS,
working from a written specification of the project requirements. In weeks 2 and 3,
Claude Code on the student's computer, on 2026-12-17 and from 2026-12-23.

## 2. What the AI wrote

Substantially all of the code, infrastructure and documentation in this repository
was drafted by the AI:

| Area | Files |
|---|---|
| Lambda source | `src/**` |
| Test suite | `tests/**` |
| CloudFormation | `infra/template-week1.yaml` |
| Scripts, load tests, capacity and cost models | `infra/*.sh`, `scripts/*`, `load-tests/*` |
| Docker | `Dockerfile`, `docker-compose.yml` |
| Documentation and architecture diagram | `docs/**`, `README.md` |
| Weekly reports | `docs/bao-cao-tuan-*.md` and the Word files; the student edits and submits them |

## 3. Who did what on AWS (weeks 2 and 3)

| Work | Who |
|---|---|
| Signing in to AWS Academy, starting the lab, pasting the credentials | The student. The AI never typed or stored a credential. On 24 December the session had run out; the AI then pressed Start Lab itself, once, and went on in AWS CloudShell, which needs no pasted credentials. |
| Commands in the lab terminal and in CloudShell: deployment, checks, tests, load tests, reading CloudWatch and Cost Explorer; ending the lab session after the last run | The AI, through the student's browser and with the student's permission |
| Screenshots of the terminal | The AI |
| Confirming the SNS subscription, receiving the alarm e-mail and photographing it | The student |
| Analysing the results and finding the causes | The AI |
| Choosing between the possible solutions | The student: POST for the integrations in week 2; in week 3, repairing the cause of the 500s instead of only describing it |
| Settings that follow from the measurements: memory, instances per function, route limits, batch size | The AI, within the direction the student had chosen |
| Hours in `WORKLOG.md` | The student |
