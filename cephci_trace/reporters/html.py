"""HTML reporter — IBM Carbon theme + hyperlinked log."""
import pathlib
from jinja2 import Template
from ..models.classification import ClassificationResult, FailureCategory

HTML_TMPL = Template(r"""
<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1"/>
<title>cephci-trace — {{ build.job }} #{{ build.number }}</title>
<link href="https://fonts.googleapis.com/css2?family=IBM+Plex+Sans:wght@400;500;600;700&family=IBM+Plex+Mono:wght@400;500&display=swap" rel="stylesheet">
<style>
:root {
  --ibm-blue:#0f62fe; --ibm-blue-hover:#0353e9; --ibm-gray-10:#f4f4f4; --ibm-gray-20:#e0e0e0; --ibm-gray-30:#c6c6c6;
  --ibm-gray-80:#393939; --ibm-gray-90:#262626; --ibm-gray-100:#161616; --ibm-text-01:#161616; --ibm-text-02:#525252;
  --ibm-support-error:#da1e28; --ibm-support-warning:#f1c21b; --ibm-support-success:#24a148; --ibm-support-info:#0043ce;
  --product:#da1e28; --env:#ff832b; --script:#0f62fe; --pass:#24a148;
  --card:#ffffff; --border:#e0e0e0;
}
*{box-sizing:border-box}
body{margin:0;font-family:'IBM Plex Sans',system-ui,Helvetica,Arial;background:var(--ibm-gray-10);color:var(--ibm-text-01);line-height:1.4}
.header{background:var(--ibm-gray-100);color:#fff;padding:20px 32px;border-bottom:4px solid var(--ibm-blue)}
.header h1{margin:0;font-size:20px;font-weight:600;letter-spacing:0.02em}
.header h1 span{font-weight:400;color:#c6c6c6}
.header p{margin:6px 0 0;color:#c6c6c6;font-size:13px}
.header p b{color:#fff}
.wrap{max-width:1280px;margin:0 auto;padding:24px}
.grid{display:grid;grid-template-columns:repeat(4,1fr);gap:16px;margin:20px 0}
.card{background:var(--card);border:1px solid var(--border);padding:16px}
.card.kpi-card{border-left:3px solid var(--ibm-gray-30)}
.card.kpi-card.product{border-left-color:var(--product)}
.card.kpi-card.env{border-left-color:var(--env)}
.card.kpi-card.script{border-left-color:var(--script)}
.kpi{font-size:32px;font-weight:600;line-height:1}
.kpi-label{font-size:11px;letter-spacing:0.16px;text-transform:uppercase;color:var(--ibm-text-02);font-weight:400}
.badge{display:inline-block;padding:2px 8px;font-size:11px;font-weight:600;letter-spacing:0.32px;text-transform:uppercase;line-height:16px}
.badge-product{background:var(--product);color:#fff}
.badge-environment{background:var(--env);color:#161616}
.badge-script{background:var(--script);color:#fff}
.badge-unknown{background:var(--ibm-gray-30);color:var(--ibm-text-01)}
.badge-sub{background:var(--ibm-gray-90);color:#fff}
.table{width:100%;border-collapse:collapse;margin-top:16px}
.table th{text-align:left;font-size:11px;letter-spacing:0.32px;text-transform:uppercase;color:var(--ibm-text-02);padding:12px 12px;background:var(--ibm-gray-10);border-bottom:1px solid var(--border);font-weight:600}
.table td{padding:16px 12px;border-bottom:1px solid var(--border);vertical-align:top;font-size:13px;background:#fff}
.table tr:hover td{background:#f4f4f4}
.evidence{font-size:12px;color:var(--ibm-text-02);margin-top:6px;line-height:1.5}
.pr{font-size:12px}
.pr a{color:var(--ibm-blue);text-decoration:none}
.pr a:hover{color:var(--ibm-blue-hover);text-decoration:underline}
.snippet{font-family:'IBM Plex Mono',monospace;font-size:11px;background:#f4f4f4;border:1px solid var(--ibm-gray-20);padding:10px;white-space:pre-wrap;max-height:160px;overflow:auto;cursor:pointer;position:relative}
.snippet:hover{border-color:var(--ibm-blue);background:#edf5ff}
.rerun{margin-top:16px;padding:12px;background:#fff8e1;border-left:3px solid var(--env);font-size:13px}
.footer{margin-top:32px;padding:16px;text-align:center;color:var(--ibm-text-02);font-size:11px;border-top:1px solid var(--border);background:#fff}
a{color:var(--ibm-blue)}
/* Modal */
.modal-overlay{display:none;position:fixed;inset:0;background:rgba(22,22,22,0.7);z-index:1000;align-items:center;justify-content:center;padding:32px}
.modal-overlay.open{display:flex}
.modal{background:#fff;max-width:90vw;max-height:90vh;width:1100px;display:flex;flex-direction:column;box-shadow:0 8px 24px rgba(0,0,0,0.3)}
.modal-header{background:var(--ibm-gray-100);color:#fff;padding:12px 16px;display:flex;justify-content:space-between;align-items:center}
.modal-header h3{margin:0;font-size:14px;font-weight:600}
.modal-close{appearance:none;background:transparent;border:none;color:#fff;font-size:20px;cursor:pointer;line-height:1;padding:4px 8px}
.modal-close:hover{background:var(--ibm-gray-80)}
.modal-body{padding:16px;overflow:auto;flex:1;background:#fff}
.modal-body pre{margin:0;font-family:'IBM Plex Mono',monospace;font-size:12px;white-space:pre-wrap;word-break:break-all;line-height:1.6}
.modal-meta{font-size:11px;color:var(--ibm-text-02);margin-bottom:12px;padding-bottom:12px;border-bottom:1px solid var(--border)}
.bx--tag{display:inline-flex;align-items:center;padding:0 8px;height:24px;font-size:11px;letter-spacing:0.32px;background:var(--ibm-gray-20);color:var(--ibm-text-01)}
.bx--tag--red{background:#ffd7d9;color:#751316}
.bx--tag--blue{background:#d0e2ff;color:#002d9c}
.bx--tag--orange{background:#fff8e1;color:#8e6a00}
.timeline{display:flex;gap:5px;align-items:center;flex-wrap:wrap}
.dot{width:12px;height:12px;border-radius:50%;border:1px solid var(--border);display:inline-block;position:relative;cursor:pointer}
.dot-pass{background:var(--pass);border-color:#198038}
.dot-fail{background:var(--product);border-color:#a2191f}
.dot-na{background:var(--ibm-gray-20);border-color:var(--ibm-gray-30)}
.dot-current{box-shadow:0 0 0 2px var(--ibm-blue);border-color:var(--ibm-blue)}
.timeline-legend{font-size:10px;color:var(--ibm-text-02);margin-top:6px}
.timeline-label{font-size:10px;color:var(--ibm-text-02);margin-left:6px}
</style>
</head>
<body>
<div class="header">
  <div style="display:flex;align-items:center;gap:12px">
    <svg width="32" height="32" viewBox="0 0 32 32" aria-hidden="true"><path fill="#0f62fe" d="M2 2h28v28H2z"/><path fill="#fff" d="M10 10h3v12H10zM15 10h3l4 6V10h3v12h-3l-4-6v6h-3z"/></svg>
    <div>
      <h1>IBM Storage Ceph <span>— TRC Analysis</span></h1>
      <p>Job <b>{{ build.job }}</b> • Build <b>#{{ build.number }}</b> • Version <b>{{ build.version or '—' }}</b> • {{ generated_at }} &nbsp; | &nbsp; Classification: Product / Environment / Script</p>
    </div>
  </div>
  {% if reruns %}<p style="margin-top:8px;font-size:12px;background:#fff8e1;color:#161616;padding:6px 10px;display:inline-block">🔁 Reruns triggered: {{ reruns|length }} — {{ reruns[0].queue_url if reruns[0].queue_url else '' }}</p>{% endif %}
</div>
<div class="wrap">

<div class="grid">
  <div class="card kpi-card"><div class="kpi-label">Total Failures</div><div class="kpi">{{ summary.total_failures }}</div><div class="kpi-label">Tests with FAIL status</div></div>
  <div class="card kpi-card product"><div class="kpi-label">Product</div><div class="kpi" style="color:var(--product)">{{ summary.by_category.product or 0 }}</div><div class="kpi-label">{{ summary.by_subreason.regression or 0 }} regression • needs PR triage</div></div>
  <div class="card kpi-card env"><div class="kpi-label">Environment</div><div class="kpi" style="color:var(--ibm-gray-80)">{{ summary.by_category.environment or 0 }}</div><div class="kpi-label">auto-rerun candidates • repo/image/infra</div></div>
  <div class="card kpi-card script"><div class="kpi-label">Script</div><div class="kpi" style="color:var(--script)">{{ summary.by_category.script or 0 }}</div><div class="kpi-label">{{ summary.new_tests|length if summary.new_tests is defined else 0 }} new tests • git history</div></div>
</div>

{% if manifest %}
<div class="card" style="margin-bottom:16px">
  <div class="kpi-label">Build Manifest <span style="text-transform:none;font-weight:400;color:var(--ibm-text-02)">— images & repos diff</span></div>
  <div style="margin-top:8px;font-size:13px;color:var(--ibm-text-02)">
    Channel: <b style="color:var(--ibm-text-01)">{{ manifest_channel }}</b> • Version: <b style="color:var(--ibm-text-01)">{{ manifest_version }}</b>
    {% if prev_version %} • Prev: <b>{{ prev_version }}</b>{% endif %}
  </div>
  {% if image_diff %}
  <div style="margin-top:10px">
    <div class="kpi-label">Image Diff (curr vs prev)</div>
    <div style="font-size:12px;margin-top:6px">
      {% for k,v in image_diff.items() %}
      <div style="padding:4px 0;border-bottom:1px solid var(--border)"><b style="font-weight:600">{{k}}</b>: <span style="color:var(--ibm-text-02)">{{v.from or '—'}}</span> → <span style="color:var(--ibm-text-01)">{{v.to}}</span></div>
      {% endfor %}
    </div>
  </div>
  {% endif %}
</div>
{% endif %}

<div class="card">
  <div style="display:flex;justify-content:space-between;align-items:center;border-bottom:1px solid var(--border);padding-bottom:12px;margin-bottom:0">
    <div class="kpi-label" style="font-size:12px;color:var(--ibm-text-01);font-weight:600">Failure Breakdown <span style="font-weight:400;color:var(--ibm-text-02)">— {{ summary.total_failures }} tests</span></div>
    <div style="font-size:11px;color:var(--ibm-text-02)">Click PR links to open GitHub • Click log link for full trace • Rerun markers show auto-triggered</div>
  </div>
<table class="table">
<thead><tr><th style="width:30%">Test</th><th style="width:14%">Classification</th><th style="width:18%">History Timeline<br><span style="font-weight:400;text-transform:none;font-size:10px;color:var(--ibm-text-02)">Last 5 builds • 9.0 → 10.0</span></th><th style="width:22%">Evidence / Suspect PRs</th><th>Action</th></tr></thead>
<tbody>
{% for c in classifications %}
<tr>
  <td>
    <div style="font-weight:600;font-size:13px;color:var(--ibm-text-01)">{{ c.test_name }}</div>
    <div style="font-size:11px;color:var(--ibm-text-02);margin-top:2px">conf {{ "%.0f"|format(c.confidence*100) }}% • {{ c.subreason.value if c.subreason else '' }}</div>
    {% if c.log_url %}
    <div style="margin-top:8px"><a href="{{ c.log_url }}" target="_blank" style="display:inline-flex;align-items:center;gap:6px;background:var(--ibm-gray-10);border:1px solid var(--border);padding:6px 10px;font-size:11px;color:var(--ibm-blue);text-decoration:none;font-family:'IBM Plex Mono',monospace">🔗 View full log: {{ c.log_url.split("/")[-1][:40] }}</a></div>
    {% endif %}
    <div class="snippet" data-full="{{ c.log_snippet|e }}" data-title="{{ c.test_name|e }}" onclick="openTrace(this)" style="display:none">{{ c.log_snippet[:500] }}</div>
  </td>
  <td>
    <span class="badge badge-{{ c.category.value }}">{{ c.category.value }}</span>
    {% if c.subreason %}<div style="margin-top:6px"><span class="badge badge-sub">{{ c.subreason.value }}</span></div>{% endif %}
    {% if c.is_new_test %}<div style="margin-top:8px"><span class="bx--tag bx--tag--blue">NEW TEST • {{ c.owner or 'unknown' }}</span></div>{% endif %}
    {% if c.rerun_triggered %}<div style="margin-top:6px"><span class="bx--tag bx--tag--orange">RERUN → {{ c.rerun_build[:30] }}</span></div>{% endif %}
  </td>
  <td>
    {% if c.history_timeline is defined and c.history_timeline %}
      <div style="display:flex;flex-direction:column;gap:3px">
        {% for h in c.history_timeline %}
          {% set bg = '"'"'#defbe6'"'"' if h.status=='"'"'PASS'"'"' else '"'"'#ffd7d9'"'"' if h.status=='"'"'FAIL'"'"' else '"'"'#f4f4f4'"'"' %}
          {% set color = '"'"'#044317'"'"' if h.status=='"'"'PASS'"'"' else '"'"'#751316'"'"' if h.status=='"'"'FAIL'"'"' else '"'"'#8d8d8d'"'"' %}
          {% set border = '"'"'#24a148'"'"' if h.status=='"'"'PASS'"'"' else '"'"'#da1e28'"'"' if h.status=='"'"'FAIL'"'"' else '"'"'#c6c6c6'"'"' %}
          <a href="{{ h.log_url }}" target="_blank" style="text-decoration:none;display:block;padding:3px 6px;background:{{ bg }};color:{{ color }};font-size:10px;font-weight:600;border-left:3px solid {{ border }};font-family:'"'"'IBM Plex Mono'"'"',monospace" title="{{ h.build }} • {{ h.status }} • {{ h.date }} — Click to open log">{{ h.build }} • {{ h.status }}</a>
        {% endfor %}
      </div>
      {% if c.history_pass_rate is not none %}
        <div class="timeline-legend">
          pass {{ "%.0f"|format(c.history_pass_rate*100) }}% • {{ c.history_total_runs }} total
        </div>
      {% endif %}
    {% else %}
      <div style="font-size:11px;color:var(--ibm-text-02)">No history</div>
    {% endif %}
  </td>
  <td>
    <div class="evidence">
      {% for e in c.evidence %}<div style="padding:2px 0">• {{ e }}</div>{% endfor %}
    </div>
    {% if c.suspect_prs %}
    <div style="margin-top:8px">
      <div class="kpi-label">Suspect PRs</div>
      {% for pr in c.suspect_prs %}<div class="pr">• <a href="{{ pr.url }}" target="_blank">#{{ pr.number }}</a> <span class="bx--tag bx--tag--blue" style="margin-left:6px">{{pr.component}} {{ "%.0f"|format(pr.confidence*100)}}%</span> <span style="color:var(--ibm-text-02)">{{ pr.title[:80] }}</span></div>{% endfor %}
    </div>
    {% endif %}
  </td>
  <td style="font-size:12px;max-width:260px;line-height:1.5">{{ c.suggested_action }}</td>
</tr>
{% else %}
<tr><td colspan="5" style="text-align:center;color:var(--ibm-text-02);padding:32px">✅ No failures — all green</td></tr>
{% endfor %}
</tbody>
</table>
</div>

{% if reruns %}
<div class="rerun">
  <b>🔁 Reruns</b> — {{ reruns|length }} rerun(s) triggered for environment/flaky failures.
  {% for r in reruns %}
  <div style="margin-top:6px;font-size:13px">Job <b>{{ r.job }}</b> build {{r.build}} → <a href="{{r.queue_url}}">{{r.queue_url}}</a> — tests: <code>{{r.tests}}</code></div>
  {% endfor %}
</div>
{% endif %}

<div class="footer">
  cephci-trace {{ version }} • Generated {{ generated_at }} • IBM Storage Ceph • <a href="https://github.com/red-hat-storage/cephci">cephci</a> • <a href="https://github.com/ceph/ceph">ceph</a> • <a href="https://github.com/ibmstorage/ceph-qe-jenkins">ceph-qe-jenkins</a>
  • <a href="trace.json">trace.json</a>
</div>

</div>

<!-- Full-trace popup (kept for clicking log link fallback) -->
<div id="traceModal" class="modal-overlay" onclick="if(event.target===this) closeTrace()">
  <div class="modal" role="dialog" aria-modal="true">
    <div class="modal-header">
      <h3 id="traceTitle">Full Stack Trace</h3>
      <button class="modal-close" onclick="closeTrace()" aria-label="Close">×</button>
    </div>
    <div class="modal-body">
      <div id="traceMeta" class="modal-meta"></div>
      <pre id="traceContent"></pre>
      <div style="margin-top:12px;display:flex;gap:8px">
        <button onclick="copyTrace()" style="appearance:none;background:var(--ibm-blue);color:#fff;border:none;padding:8px 16px;font-size:12px;font-weight:600;cursor:pointer">Copy</button>
        <button onclick="closeTrace()" style="appearance:none;background:#fff;border:1px solid var(--border);padding:8px 16px;font-size:12px;cursor:pointer">Close</button>
      </div>
    </div>
  </div>
</div>
<script>
function openTrace(el){
  const full = el.getAttribute('data-full');
  const title = el.getAttribute('data-title');
  document.getElementById('traceTitle').textContent = title + ' — Full Trace';
  document.getElementById('traceMeta').textContent = 'Full log • ' + full.length + ' chars — Click Copy to copy';
  document.getElementById('traceContent').textContent = full;
  document.getElementById('traceModal').classList.add('open');
  document.body.style.overflow='hidden';
}
function closeTrace(){
  document.getElementById('traceModal').classList.remove('open');
  document.body.style.overflow='';
}
function copyTrace(){
  const t=document.getElementById('traceContent').textContent;
  navigator.clipboard.writeText(t).then(()=>{const b=document.activeElement;b.textContent='Copied!';setTimeout(()=>b.textContent='Copy',1500)});
}
document.addEventListener('keydown',e=>{if(e.key==='Escape') closeTrace()});
</script>
</body>
</html>
""")

class HTMLReporter:
    def render(self, result: ClassificationResult, extra: dict|None=None, output_dir: str|pathlib.Path|None=None) -> str:
        extra = extra or {}
        html = HTML_TMPL.render(
            build=result.build_info,
            generated_at=result.generated_at,
            summary=result.summary(),
            classifications=result.classifications,
            reruns=result.reruns,
            version=extra.get("version","0.1.0"),
            manifest=extra.get("manifest"),
            manifest_channel=extra.get("manifest_channel","nightly"),
            manifest_version=extra.get("manifest_version",""),
            prev_version=extra.get("prev_version",""),
            image_diff=extra.get("image_diff"),
        )
        if output_dir:
            out = pathlib.Path(output_dir)
            out.mkdir(parents=True, exist_ok=True)
            (out / "index.html").write_text(html)
            (out / "report.html").write_text(html)
        return html
