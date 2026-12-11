# Deployment audit and repair report

## Scope and approach

Reviewed the supplied main-branch ZIP as an independent snapshot, not a live Git checkout. Two passes covered repository structure, dependency declarations, CI, dashboard entry point and artifact discovery, offline tests and artifact integrity. Changes are intentionally limited to reproducible or directly identified deployment risks; no model behavior, benchmark labels, or provider safety gates were relaxed.

## Repairs

| Area | Finding and repair |
|---|---|
| Member 1 CI | Root workflow referenced nonexistent `member1_log_intel/`. Restored maintained `log_intel/ci/member1-tests.yml` to the root workflow. Corrects triggers, working directory and artifact path. Existing failing regression now passes. |
| Main CI | Added main-branch push validation and source compilation, retaining existing Python 3.12 test job. |
| Dashboard startup | Explicit repository import root and repository-relative default artifacts path avoid dependency on launch working directory. |
| Dashboard security | Removed browser-controlled server filesystem path input. Operators may set `TRIAGE_ARTIFACT_ROOT`; deploy only with trusted artifacts and appropriate authentication. |
| Artifact discovery | Reject malformed non-string schema versions without crashing, avoid following an external experiment container, handle path resolution errors, and warn prominently about failed experiment integrity checks. |
| Documentation | Corrected supported Python range, provider variable (`OPENAI_API_KEY`), module CLI invocation and dashboard launch instructions. |
| Historical artifacts | Restored CRLF bytes for 18 files only after verifying each restored byte sequence against its existing SHA-256 digest. No manifest hashes were rewritten. |
| Regression tests | Added six offline test cases covering malformed manifest versions, symlink containment and CI template consistency. |

## Verification

Environment: Linux, Python 3.13.5 (outside the declared supported 3.10–3.12 range), pytest 9.0.2. This environment is not a substitute for target Python 3.12 CI.

- Initial root suite collection blocked by missing Streamlit. Initial suite excluding dashboard tests: 936 passed, 3 skipped, 2 failed because OpenAI SDK was absent.
- Initial Member 1 suite: 171 passed, 1 failed (obsolete workflow), 1 warning.
- After first repairs: root suite 936 passed, 3 skipped, 2 deselected; Member 1 suite 172 passed, 1 warning.
- After second code review and new regressions: root suite 942 passed, 3 skipped, 2 deselected, excluding the dashboard test module. Member 1 suite unchanged after its successful rerun.
- Python compileall passed across app, source, evaluation, experiments, scripts, examples, tests and Member 1 source.
- Experiment runner module `--help` succeeded. Dashboard data loader ran on supplied artifacts without Streamlit.
- Artifact verification after restoring exact bytes: phase3_smoke_keyword_severity 6/7, phase3_smoke_repro 6/7, phase4_baseline_run 6/7, review1_synthetic_smoke 13/13. Each of the first three still lacks `run.log`; recover the genuine files or regenerate new runs, not historical hashes. These are synthetic artifacts, not real benchmark results.

## Outstanding deployment gates

- Installing missing Streamlit and OpenAI SDK failed because DNS/network access to the package index is unavailable. Eight dashboard test functions and two SDK-dependent tests were not fully run. No live LLM call or real benchmark run was attempted.
- Python 3.12, Windows, GitHub Actions, actual Streamlit server startup and production hosting were not available to verify here. Dependency lock and target-specific security scan remain outstanding. Do not treat this package as certified production-ready.
- Existing Member 1 sklearn clustering warning remains; no failure observed in that test.
- No hosting target was specified. Kept the existing Streamlit dashboard deployment path instead of inventing a new API or hosting architecture.

## Before deployment (from repository root, Python 3.12)

```bash
python -m pip install -r requirements.txt
python -m pip check
python -m pytest -q
python -m pytest -q log_intel/tests
python -m streamlit run app/dashboard.py
```

Use an isolated environment; set provider keys only via trusted environment/secrets when required. Verify the full suite, run the dashboard in the target environment and recover or regenerate the incomplete historical artifacts before relying on their results. For external access, place the dashboard behind authentication and use a trusted artifact directory without sensitive data.
