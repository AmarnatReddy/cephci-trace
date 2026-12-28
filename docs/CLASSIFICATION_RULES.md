# Classification Rules — Detailed

## 1) Product Issue

**When:** Test stage is `test` (not setup), infra healthy, log contains Ceph assertion/health, or PR correlation strong.

**PR Correlation Heuristics:**
- Map test name → component via `COMPONENT_MAP` (rgw → src/rgw, rbd → src/librbd, etc.)
- For each PR merged between `prev_build` → `curr_build`, score:
  - `+0.4` if PR component == test component
  - `+0.2` if labels contain `needs-qa|urgent|blocker|regression`
  - `+0.1` if >10 files changed
  - `+0.1` if title contains `fix|bug|regression|crash`
- Threshold `>=0.3` to surface; top 5 shown in report.

**Required artifact:** PR list links in HTML + JSON `suspect_prs`.

**Suggested action:** *Check suspect PRs; if confirmed, file BZ and block promotion.*

**Future enhancement:** cross-ref downstream `qe-ceph-manifest` PR timeline vs Ceph PR merge timestamps.

## 2) Environment Issue

**When:** `stage ∈ {setup, deploy, bootstrap, install}` or log matches:

| Subreason | Patterns |
|-----------|----------|
| `repo` | `404 Not Found *.repo`, `Failed to download *.repo`, `Repository not found`, `yum/dnf failed repo` |
| `image_pull` | `ImagePullBackOff`, `ErrImagePull`, `Failed to pull image`, `manifest unknown`, `unauthorized image`, `podman/docker pull failed` |
| `infra` | `SSH timeout`, `Connection timed out`, `node NotReady`, `infra failure`, `disk full`, `No space left` |
| `network` | `DNS fail`, `Temporary failure in name resolution`, `Network is unreachable`, proxy errors |
| `setup` | `cluster deployment failed`, `cephadm failed`, `bootstrap failed` |

**Confidence:**
- `0.85` if stage==setup AND pattern matched
- `0.65` otherwise (setup fail with env keywords but no regex hit)
- generic setup failures auto-flagged at `0.65` even without regex (e.g., unknown infra error)

**Action:** `rerun_triggered = true`, `RerunManager.trigger()` builds selective rerun param `RERUN_TESTS=<csv>`. Rerun result appended to `trace.json#reruns` and HTML banner. If rerun passes, downstream reporter marks original as `environment (resolved by rerun)`.

**Report field:** `subreason` distinguishes repo vs image for quick infra drill-down.

## 3) Script Issue

**When:** Log has harness traceback (`Traceback ... AttributeError/KeyError/... in cephci/` paths) OR test not in history.

**History lookup:**
- `HistoryStore.lookup(test_name)` → `{total_runs, passes, fails, first_seen, owner}`
- `new_threshold_runs = 5` (configurable)
- If lookup is `None` OR `total_runs < threshold` → `NEW_TEST`
- Else if `total_runs >= threshold` and harness traceback present → `harness_bug` / `flaky`

| Subreason | Condition | Confidence | Notification |
|-----------|-----------|------------|--------------|
| `new_test` | harness traceback + new | 0.8 | Slack DM to `owner` + Jira AI (`create_ai()` stub) |
| `harness_bug` | harness traceback + old | 0.65 | Rerun; if rerun fails again → annotate as script |
| `flaky` | intermittent pass/fail across history (pass_rate 30-70%) | 0.6 | Rerun; track in dashboard |

**Owner resolution:**
- `history.owner` takes priority
- Else `test_result.owner` (from cephci `git log --format=author` on test file)
- Else `config.notify.owner_map[component]`
- All propagated to `classification.owner` and HTML badge `🆕 NEW TEST • owner: ...`

**Suggested actions:**
- New: *Notify owner carol@ibm.com: new test needs validation. Create AI.*
- Flaky: *Rerun: old test with harness error may be flaky env. If rerun fails, triage as script bug.*

## 4) Priority & Tie-Breaking

1. Environment (highest, infra before product/script)
2. Script new/harness
3. Product (fallback)

If env analyzer returns result but history suggests new test, we **keep** environment and *enrich* evidence with “new test” annotation — because repo/image failures mask script truth.

## 5) Confidence Calibration

| Confidence | Meaning | Action |
|------------|---------|--------|
| ≥0.8 | High — strong regex + stage + correlation | Auto-label, consider gate (e.g., block product promotion) |
| 0.6–0.8 | Medium — single signal | Report as guessed; keep rerun option |
| <0.6 | Low — default product bucket | Suggest manual review or LLM assist |

Manual override file: drop `config/overrides.yaml` mapping `test_name → category` to correct drift; audited monthly.

## 6) Examples

**Product:** `test_rgw_buckets` fails with `AssertionError expected 200 got 500` + `OSD_DOWN` — PR #67891 touching `src/rgw` merged between 394→395 scores 0.9 → listed as suspect.

**Environment repo:** `test_setup` setup stage `404 Not Found IBM-CEPH-9.9.2-xxx.repo` → `environment/repo`, rerun triggered; rerun build #396 linked in report.

**Script new:** `test_cephfs_mount` harness `AttributeError: CephFS.mount_v2` and `total_runs=1` seeded as new → `script/new_test`, Slack to `carol@ibm.com`, AI draft payload logged.

