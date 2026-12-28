# cephci-trace — Test Regression Analysis and Classification Engine

> Automated failure triage for cephci **BVT & Sanity** runs.  
> Classifies every failure as **Product / Environment / Script** issue, correlates with Ceph PRs, triggers reruns, and publishes an analysis report alongside the Jenkins report.

```
Jenkins BVT/Sanity Run
        │
        ▼
┌─────────────────────────────────┐
│  Collectors                     │  Jenkins API, Build Manifest, Ceph PRs, History Store
│  (jenkins / manifest / ceph)    │
└──────────┬──────────────────────┘
           ▼
┌─────────────────────────────────┐
│  Analyzers                      │  Log parsing + heuristics
│  • product  • env  • script     │
└──────────┬──────────────────────┘
           ▼
┌─────────────────────────────────┐
│  Classification Engine          │  Orchestrates analyzers, ranks confidence
│  + PR Correlation               │  Maps failures → PRs between builds
└──────────┬──────────────────────┘
           ▼
┌─────────────────────────────────┐
│  Actions                        │  Rerun trigger, owner notify, AI creation
└──────────┬──────────────────────┘
           ▼
┌─────────────────────────────────┐
│  Reporters                      │  HTML + JSON report → Jenkins publisher
└─────────────────────────────────┘
```

## Classification Logic (Day-1 → Day-4 TFA ready)

| Class | Signal | Action |
|-------|--------|--------|
| **Product Issue** | Test logic failure after infra OK; correlates to Ceph PRs merged between `prev_build` → `curr_build` | List suspect PRs (component match + file touch + label) with link & confidence |
| **Environment Issue** | Setup phase fail: `repo 404`, `image pull backoff`, DNS, SSH, infra `5xx` | Tag sub-reason (`repo`/`image`/`infra`) + **auto-trigger rerun** via Jenkins API |
| **Script Issue** | Exception in `cephci` harness / new test not in history | Check history store: if **new** → notify author + create AI; if **old+flaky** → rerun & re-classify |

## Quick Start

```bash
# 1. Install
pip install -e .

# 2. Configure (copy example)
cp config/trace.example.yaml config/trace.yaml
# edit JENKINS_URL, GITHUB_TOKEN, manifest URL

# 3. Run analysis on a Jenkins build
cephci-trace analyze \
  --jenkins-url https://jenkins.example.com \
  --job "cephci-bvt" --build 395 \
  --manifest https://raw.githubusercontent.com/ibmstorage/qe-ceph-manifest/main/ibm/9.2.yaml \
  --prev-build 394

# 4. View report
open reports/trace-395/index.html
```

## Integration with ceph-qe-jenkins

Add to your `Jenkinsfile` post stage:

```groovy
post {
  always {
    sh 'cephci-trace analyze --job $JOB_NAME --build $BUILD_NUMBER --publish'
    publishHTML([reportDir: 'reports/trace-${BUILD_NUMBER}', reportFiles: 'index.html', reportName: 'TRACE Analysis'])
    archiveArtifacts 'reports/trace-*/trace.json'
  }
}
```

See `scripts/jenkinsfile.example` and `docs/ARCHITECTURE.md`.

## Repos Integrated

- **cephci**: https://github.com/red-hat-storage/cephci
- **ceph-qe-jenkins**: https://github.com/ibmstorage/ceph-qe-jenkins
- **ceph upstream**: https://github.com/ceph/ceph
- **manifests**: https://github.com/ibmstorage/qe-ceph-manifest

## CLI Reference

```
cephci-trace analyze   --job --build [--manifest] [--prev-build] [--publish] [--rerun]
cephci-trace prs       --from-tag v20.2.2-394 --to-tag v20.2.2-395  (ceph PR delta)
cephci-trace history   --test-suite sanity --last-n 20              (history lookup)
cephci-trace rerun     --job --build --tests <list>
cephci-trace report    --input trace.json --format html
```

## Config — `config/trace.yaml`

```yaml
jenkins:
  url: https://jenkins.ceph.lab
  user: trace-bot
  token: ${JENKINS_TOKEN}

github:
  token: ${GITHUB_TOKEN}
  ceph_repo: ceph/ceph
  cephci_repo: red-hat-storage/cephci

manifest:
  url: https://raw.githubusercontent.com/ibmstorage/qe-ceph-manifest/main/ibm/9.2.yaml
  channel: nightly  # nightly | stable | rc | released

classification:
  rerun_on_env: true
  rerun_on_flaky_script: true
  notify_new_script_owner: true

report:
  output_dir: ./reports
  publish_to_jenkins: true
```

## Timeline — 4 Day TFA

- **Day 1**: Scaffold, Jenkins + manifest collectors, log heuristics, HTML report
- **Day 2**: Ceph PR correlation (git log + GitHub API), history store (SQLite), rerun hook
- **Day 3**: Jenkins pipeline integration, owner notification, AI stub, e2e on real BVT
- **Day 4**: Hardening, dashboards, docs, handover

---
Generated for IBM Storage Ceph QE • 2026-12-23
