# TRC Runbook

## Daily BVT/Sanity Flow

1. Jenkins kicks BVT + Sanity (cron/trigger).
2. Tests run via cephci → JUnit at `results/junit.xml` + `testReport`.
3. `post { cephci-trace analyze --rerun }` runs.
4. Reports available: `reports/trace-<BUILD>/index.html` + `trace.json`.
5. If env/flaky → auto-rerun queued; its report appends under `reruns[]`.
6. Slack/email owner for new script failures.

## Manual Triage

```bash
# Offline with local files (no Jenkins)
cephci-trace analyze --job cephci-bvt --build 395 --local-junit config/sample-junit.xml

# With Jenkins
cephci-trace analyze --job cephci-bvt --build 395 --jenkins-url https://jenkins.ceph.lab

# Rerun specifically
cephci-trace rerun --job cephci-bvt --build 395 --tests test_setup,test_deploy_images

# PR delta
cephci-trace prs --from-tag v20.2.2-394 --to-tag v20.2.2-395

# History
cephci-trace history --all
cephci-trace history --test-name test_rgw_buckets --seed
```

## Override a Misclassification

Create `config/overrides.yaml`:
```yaml
overrides:
  test_rgw_buckets: {category: product, subreason: regression, owner: rgw-qe@ibm.com}
```

## Dashboard

Grafana import: `dashboards/grafana/trace-overview.json` (TODO: wire Loki/Prom metrics).
Metrics to emit (future): `trace_failures_total{category,subreason}`, `trace_reruns_total`.

## Troubleshooting

| Symptom | Fix |
|---------|-----|
| No failures parsed | Check Jenkins `testReport` plugin enabled; fallback `--local-junit` |
| PR list empty | Set `GITHUB_TOKEN`; check tag names (20.2.2-395 vs v20.2.2) |
| Rerun not triggered | Check `jenkins.token` has build perm; verify `RERUN_TESTS` param exists in job |
| History shows all new | Seed: `cephci-trace history --seed`; or configure `history.backend=json` and ingest past runs |

