"""CLI for cephci-trace — now with log-server + LLM."""
from __future__ import annotations
import pathlib, json, sys
import click
from rich.console import Console
from rich.table import Table
from .config import load_config
from .engine.triage import run_triage
from .reporters.json_report import JSONReporter
from .reporters.html import HTMLReporter
from .notifiers.script_owner import ScriptOwnerNotifier

console=Console()

@click.group()
@click.option("--config", "-c", default=None, help="path to trace.yaml")
@click.pass_context
def main(ctx, config):
    ctx.ensure_object(dict)
    ctx.obj["config"] = load_config(config)
    ctx.obj["config_path"] = config

@main.command("analyze")
@click.option("--job", required=True, help="Jenkins job name (e.g. cephci-bvt)")
@click.option("--build", required=True, help="Build number")
@click.option("--jenkins-url", default=None, help="Jenkins base URL (https://149.81.216.83/)")
@click.option("--jenkins-user", default=None)
@click.option("--jenkins-token", default=None)
@click.option("--manifest", default=None, help="manifest YAML url/path")
@click.option("--channel", default="nightly")
@click.option("--prev-build", default=None, help="prev build version/channel")
@click.option("--github-token", default=None)
@click.option("--log-base", default=None, help="log server base e.g. http://9.11.121.102/logs (IBM layout under /IBM/<stream>/<rhel>/<sanity|bvt|regression>/…)")
@click.option("--job-kind", default=None, type=click.Choice(["sanity","bvt","regression","extended_regression","executor","released"]), help="log lane under /mnt/cephci (auto from job name if omitted)")
@click.option("--local-junit", default=None, type=click.Path(exists=True), help="local JUnit XML for offline")
@click.option("--trace-json", default=None, type=click.Path(exists=True), help="local synthetic trace.json")
@click.option("--output-dir", default=None, help="report output dir (default reports/trace-<build>)")
@click.option("--publish", is_flag=True, help="try to publish description to Jenkins")
@click.option("--rerun", is_flag=True, help="auto-trigger rerun for env/flaky")
@click.option("--notify-owner", is_flag=True, help="notify new test owners")
@click.option("--with-llm", is_flag=True, help="enable LLM hybrid (needs ollama/watsonx on 10.64.66.91)")
@click.pass_context
def analyze(ctx, job, build, jenkins_url, jenkins_user, jenkins_token, manifest, channel, prev_build, github_token, log_base, job_kind, local_junit, trace_json, output_dir, publish, rerun, notify_owner, with_llm):
    cfg=ctx.obj["config"]
    jenkins_url = jenkins_url or cfg.get("jenkins",{}).get("url")
    jenkins_user = jenkins_user or cfg.get("jenkins",{}).get("user")
    jenkins_token = jenkins_token or cfg.get("jenkins",{}).get("token")
    manifest = manifest or cfg.get("manifest",{}).get("url")
    channel = channel or cfg.get("manifest",{}).get("channel","nightly")
    log_base = log_base or cfg.get("log_server",{}).get("base_url") or cfg.get("log_base")
    if job_kind:
        cfg.setdefault("history", {})["job_kind"] = job_kind
    if with_llm:
        # enable llm in cfg for this run
        cfg.setdefault("llm", {})["enabled"] = True

    from .utils.log_paths import infer_job_kind
    kind = job_kind or cfg.get("history", {}).get("job_kind") or infer_job_kind(job_name=job, path=log_base or "")
    console.print(f"[bold cyan]cephci-trace analyze[/] job={job} build={build} kind={kind} manifest={manifest} channel={channel} log_base={log_base or 'jenkins'} llm={'on' if with_llm or cfg.get('llm',{}).get('enabled') else 'off'}")

    if not output_dir:
        output_dir = f"{cfg.get('report',{}).get('output_dir','./reports')}/trace-{build}"
    out_path = pathlib.Path(output_dir)

    result = run_triage(
        job=job, build=build,
        manifest_url=manifest, channel=channel, prev_build=prev_build,
        config=cfg, jenkins_url=jenkins_url, jenkins_user=jenkins_user, jenkins_token=jenkins_token,
        github_token=github_token or cfg.get("github",{}).get("token"),
        local_junit=local_junit, trace_json=trace_json, log_base=log_base, do_rerun=rerun,
    )

    classification=result["classification"]
    suite=result["suite"]
    summary=result["summary"]

    table=Table(title=f"TRC Summary — {job} #{build}", show_lines=False)
    table.add_column("Category", style="bold")
    table.add_column("Count", justify="right")
    table.add_column("Subreasons")
    cats=summary.get("by_category",{})
    subs=summary.get("by_subreason",{})
    for cat in ["product","environment","script","unknown"]:
        if cat in cats:
            table.add_row(cat, str(cats[cat]), ", ".join(f"{k}={v}" for k,v in subs.items()))
    table.add_row("TOTAL", str(summary.get("total_failures",0)), "")
    console.print(table)

    if summary.get("rerun_candidates"):
        console.print(f"[yellow]Rerun candidates ({len(summary['rerun_candidates'])}):[/] {summary['rerun_candidates']}")
    if summary.get("new_tests"):
        console.print(f"[cyan]New tests:[/] {summary['new_tests']}")
    if summary.get("llm_used"):
        console.print(f"[magenta]LLM hybrid: enabled ({cfg.get('llm',{}).get('model','ollama')})[/]")
    if result["rerun"]:
        console.print(f"[green]Rerun triggered:[/] {result['rerun']}")

    jr=JSONReporter(); hr=HTMLReporter()
    extra={
        "manifest": result.get("manifest"),
        "manifest_channel": channel,
        "manifest_version": getattr(suite.build_info,"version","") if suite.build_info else "",
        "prev_version": result.get("prev_build",{}).get("version","") if isinstance(result.get("prev_build"), dict) else "",
        "image_diff": None,
        "version": cfg.get("version","0.1.0"),
        "llm_used": summary.get("llm_used", False),
    }
    if result.get("curr_build") and result.get("prev_build"):
        try:
            from .collectors.manifest import ManifestCollector
            mc=ManifestCollector(manifest or "", channel=channel)
            extra["image_diff"]=mc.diff_images(result["curr_build"], result["prev_build"])
        except Exception:
            pass

    json_path = jr.write(classification, out_path / "trace.json", extra=extra)
    hr.render(classification, extra=extra, output_dir=out_path)
    console.print(f"[green]Reports written:[/] {json_path}  &  {out_path/'index.html'}")
    if log_base:
        console.print(f"[dim]Log source: {log_base}/{job}/{build}/[/]")

    if notify_owner:
        notifier=ScriptOwnerNotifier(cfg)
        for c in classification.classifications:
            if c.category.value=="script" and c.is_new_test:
                info=notifier.notify_new_test(c, classification.build_info)
                ai=notifier.create_ai(c, classification.build_info)
                console.print(f"[magenta]Notified owner {c.owner} for {c.test_name}: {info} AI={ai}")

    if publish and jenkins_url:
        from .reporters.jenkins_publisher import JenkinsPublisher
        pub=JenkinsPublisher(jenkins_url, jenkins_user or "", jenkins_token or "")
        pub.set_description(job, build, f"{jenkins_url}/job/{job}/{build}/artifact/reports/trace-{build}/index.html", summary)
        console.print(f"[dim]Published Jenkins description[/]")

    sys.exit(0)

@main.command("prs")
@click.option("--from-tag", required=True)
@click.option("--to-tag", required=True)
@click.option("--github-token", default=None)
@click.option("--ceph-repo", default="ceph/ceph")
def prs_cmd(from_tag, to_tag, github_token, ceph_repo):
    from .collectors.ceph_prs import CephPRCollector
    col=CephPRCollector(github_token=github_token or "", ceph_repo=ceph_repo)
    prs=col.prs_between_tags(from_tag, to_tag)
    console.print(f"[bold]PRs between {from_tag}..{to_tag}: {len(prs)}[/]")
    for pr in prs[:20]:
        console.print(f"#{pr.number} [{pr.component}] {pr.title} — {pr.url} labels={pr.labels}")

@main.command("history")
@click.option("--test-name", default=None)
@click.option("--all", "show_all", is_flag=True)
@click.option("--seed", is_flag=True, help="seed example history")
@click.pass_context
def history_cmd(ctx, test_name, show_all, seed):
    cfg=ctx.obj["config"]
    from .storage.history_store import HistoryStore
    hist_cfg=cfg.get("history",{})
    hs=HistoryStore(backend=hist_cfg.get("backend","sqlite"), sqlite_path=hist_cfg.get("sqlite_path",".trace/history.db"), json_path=hist_cfg.get("json_path",".trace/history.json"))
    if seed:
        hs.seed_example(); console.print("[green]Seeded example history[/]")
    if test_name:
        console.print(hs.lookup(test_name))
    elif show_all:
        console.print(json.dumps(hs.all(), indent=2))
    else:
        console.print(f"History entries: {len(hs.all())} — use --all to dump")

@main.command("rerun")
@click.option("--job", required=True)
@click.option("--build", required=True)
@click.option("--tests", required=True, help="comma separated test names")
@click.option("--jenkins-url", default=None)
@click.pass_context
def rerun_cmd(ctx, job, build, tests, jenkins_url):
    cfg=ctx.obj["config"]
    jenkins_url = jenkins_url or cfg.get("jenkins",{}).get("url")
    from .collectors.jenkins import JenkinsCollector
    jc=JenkinsCollector(jenkins_url, cfg.get("jenkins",{}).get("user",""), cfg.get("jenkins",{}).get("token",""))
    params={cfg.get("rerun",{}).get("jenkins_rerun_param","RERUN_TESTS"): tests}
    url=jc.trigger_rerun(job, params=params)
    console.print(f"[green]Rerun triggered:[/] {url} for {tests}")

@main.command("report")
@click.option("--input", "inp", required=True, type=click.Path(exists=True))
@click.option("--format", "fmt", default="html", type=click.Choice(["html","json"]))
@click.option("--output-dir", default="./reports/manual")
def report_cmd(inp, fmt, output_dir):
    import json
    from .models.test_result import TestResult, TestSuiteResult, BuildInfo
    from .models.classification import ClassificationResult, Classification, FailureCategory, SubReason
    data=json.loads(pathlib.Path(inp).read_text())
    cr=ClassificationResult(build_job=data["build"].get("job",""), build_number=data["build"].get("number",""), build_info=data["build"])
    for f in data.get("failures",[]):
        cr.classifications.append(Classification(
            test_name=f["test"], category=FailureCategory(f["category"]), subreason=SubReason(f["subreason"]) if f.get("subreason") else None,
            confidence=f.get("confidence",0), evidence=f.get("evidence",[]), suspect_prs=f.get("suspect_prs",[]),
            rerun_triggered=f.get("rerun_triggered",False), is_new_test=f.get("is_new_test",False), owner=f.get("owner",""), suggested_action=f.get("suggested_action","")
        ))
    cr.generated_at=data.get("generated_at","")
    if fmt=="html":
        hr=HTMLReporter()
        hr.render(cr, output_dir=output_dir)
        console.print(f"[green]HTML written to {output_dir}/index.html[/]")
    else:
        console.print(json.dumps(data, indent=2))

if __name__=="__main__":
    main()
