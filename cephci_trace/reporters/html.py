"""HTML reporter — IBM Carbon theme, readable failure cards."""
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
  --ibm-gray-70:#525252; --ibm-gray-80:#393939; --ibm-gray-90:#262626; --ibm-gray-100:#161616;
  --ibm-text-01:#161616; --ibm-text-02:#525252;
  --product:#da1e28; --env:#ff832b; --script:#0f62fe; --pass:#24a148;
  --card:#ffffff; --border:#e0e0e0; --row-gap:20px;
}
*{box-sizing:border-box}
body{margin:0;font-family:'IBM Plex Sans',system-ui,Helvetica,Arial;background:#e8e8e8;color:var(--ibm-text-01);line-height:1.55;font-size:15px}
.header{background:var(--ibm-gray-100);color:#fff;padding:24px 40px;border-bottom:4px solid var(--ibm-blue)}
.header h1{margin:0;font-size:24px;font-weight:600;letter-spacing:0.01em}
.header h1 span{font-weight:400;color:#c6c6c6}
.header p{margin:8px 0 0;color:#c6c6c6;font-size:14px;line-height:1.5}
.header p b{color:#fff;font-weight:600}
.wrap{max-width:1440px;margin:0 auto;padding:28px 32px 48px}
.grid{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:16px;margin:0 0 28px}
.card{background:var(--card);border:1px solid var(--border);padding:18px 20px;border-radius:2px}
.card.kpi-card{border-left:4px solid var(--ibm-gray-30)}
.card.kpi-card.product{border-left-color:var(--product)}
.card.kpi-card.env{border-left-color:var(--env)}
.card.kpi-card.script{border-left-color:var(--script)}
.kpi{font-size:36px;font-weight:600;line-height:1.1;margin:6px 0}
.kpi-label{font-size:12px;letter-spacing:0.16px;text-transform:uppercase;color:var(--ibm-text-02);font-weight:500}
.badge{display:inline-block;padding:4px 10px;font-size:12px;font-weight:600;letter-spacing:0.32px;text-transform:uppercase;line-height:1.2;border-radius:2px}
.badge-product{background:var(--product);color:#fff}
.badge-environment{background:var(--env);color:#161616}
.badge-script{background:var(--script);color:#fff}
.badge-unknown{background:var(--ibm-gray-30);color:var(--ibm-text-01)}
.badge-sub{background:var(--ibm-gray-90);color:#fff}
.bx--tag{display:inline-flex;align-items:center;padding:0 10px;height:26px;font-size:12px;letter-spacing:0.32px;background:var(--ibm-gray-20);color:var(--ibm-text-01);border-radius:2px}
.bx--tag--red{background:#ffd7d9;color:#751316}
.bx--tag--blue{background:#d0e2ff;color:#002d9c}
.bx--tag--orange{background:#fff8e1;color:#8e6a00}
a{color:var(--ibm-blue)}
a:hover{color:var(--ibm-blue-hover)}

.section-head{display:flex;justify-content:space-between;align-items:flex-end;gap:16px;margin-bottom:16px;flex-wrap:wrap}
.section-title{font-size:18px;font-weight:600;margin:0;color:var(--ibm-text-01)}
.section-sub{font-size:13px;color:var(--ibm-text-02);margin:4px 0 0}
.hint{font-size:13px;color:var(--ibm-text-02);max-width:420px;text-align:right}

.fail-list{display:flex;flex-direction:column;gap:var(--row-gap)}
.fail-card{background:#fff;border:1px solid var(--border);border-radius:2px;overflow:hidden;box-shadow:0 1px 2px rgba(0,0,0,0.04)}
.fail-card:hover{border-color:#c6c6c6}
.fail-top{display:grid;grid-template-columns:minmax(280px,1.4fr) 160px minmax(200px,0.9fr);gap:0;border-bottom:1px solid var(--border)}
.fail-main{padding:20px 22px}
.fail-class{padding:20px 16px;border-left:1px solid var(--border);background:#fafafa}
.fail-action{padding:20px 18px;border-left:1px solid var(--border);font-size:14px;line-height:1.55;color:var(--ibm-text-01);background:#fafafa}
.test-suite{font-size:12px;color:var(--ibm-text-02);font-weight:500;letter-spacing:0.02em;margin-bottom:4px}
.test-name{font-size:16px;font-weight:600;color:var(--ibm-text-01);line-height:1.35;word-break:break-word}
.test-meta{margin-top:8px;font-size:13px;color:var(--ibm-text-02)}
.log-link{display:inline-flex;align-items:center;gap:6px;margin-top:12px;background:#edf5ff;border:1px solid #a6c8ff;padding:8px 12px;font-size:13px;color:var(--ibm-blue);text-decoration:none;font-weight:500;border-radius:2px}
.log-link:hover{background:#d0e2ff;text-decoration:none}
.class-stack{display:flex;flex-direction:column;gap:8px;align-items:flex-start}
.owner{font-size:12px;color:var(--ibm-text-02);margin-top:4px;word-break:break-all}

.fail-bottom{display:grid;grid-template-columns:minmax(220px,0.85fr) minmax(0,1.4fr);gap:0}
.fail-timeline{padding:16px 20px 20px;border-right:1px solid var(--border);background:#fcfcfc}
.fail-evidence{padding:16px 20px 20px}
.col-label{font-size:11px;font-weight:600;letter-spacing:0.08em;text-transform:uppercase;color:var(--ibm-text-02);margin-bottom:10px}

.timeline-stack{display:flex;flex-direction:column;gap:6px;max-height:220px;overflow:auto;padding-right:4px}
.tl-item{display:flex;align-items:center;justify-content:space-between;gap:8px;padding:7px 10px;font-size:12px;font-weight:600;border-left:4px solid;font-family:'IBM Plex Mono',monospace;text-decoration:none;line-height:1.3;border-radius:0 2px 2px 0}
.tl-pass{background:#defbe6;color:#044317;border-left-color:#24a148}
.tl-fail{background:#ffd7d9;color:#751316;border-left-color:#da1e28}
.tl-na{background:#f4f4f4;color:#8d8d8d;border-left-color:#c6c6c6}
.tl-last-pass{box-shadow:inset 0 0 0 1px #24a148;font-weight:700}
.tl-last-pass .tl-tag{background:#24a148;color:#fff;font-size:10px;padding:1px 6px;border-radius:2px;letter-spacing:0.04em;margin-left:6px}
.tl-item:hover{filter:brightness(0.97)}
.timeline-legend{font-size:12px;color:var(--ibm-text-02);margin-top:10px}

.evidence{font-size:14px;color:var(--ibm-text-01);line-height:1.5}
.ev-item{padding:8px 0;border-bottom:1px solid #f0f0f0;word-break:break-word}
.ev-item:last-child{border-bottom:none}
.ev-item::before{content:"• ";color:var(--ibm-gray-70);font-weight:700}
.ev-more{display:none}
.ev-toggle{appearance:none;background:transparent;border:none;color:var(--ibm-blue);font-size:13px;font-weight:600;padding:8px 0 0;cursor:pointer;font-family:inherit}
.ev-toggle:hover{text-decoration:underline}
.pr-block{margin-top:14px;padding-top:12px;border-top:1px solid var(--border)}
.pr{font-size:13px;margin:8px 0;line-height:1.45}
.pr a{font-weight:600;text-decoration:none}
.pr a:hover{text-decoration:underline}
.pr-hint{font-size:12px;color:var(--ibm-text-02);margin-top:2px;margin-left:2px;font-family:'IBM Plex Mono',monospace;word-break:break-all}

.rerun{margin-top:20px;padding:14px 16px;background:#fff8e1;border-left:4px solid var(--env);font-size:14px}
.footer{margin-top:36px;padding:18px;text-align:center;color:var(--ibm-text-02);font-size:12px;border-top:1px solid var(--border);background:#fff}
.filters{display:flex;gap:8px;flex-wrap:wrap;margin-bottom:16px}
.filt{appearance:none;border:1px solid var(--border);background:#fff;padding:8px 12px;font-size:13px;font-weight:500;cursor:pointer;font-family:inherit;border-radius:2px}
.filt.active,.filt:hover{border-color:var(--ibm-blue);color:var(--ibm-blue);background:#edf5ff}

/* Modal */
.modal-overlay{display:none;position:fixed;inset:0;background:rgba(22,22,22,0.7);z-index:1000;align-items:center;justify-content:center;padding:32px}
.modal-overlay.open{display:flex}
.modal{background:#fff;max-width:92vw;max-height:90vh;width:1100px;display:flex;flex-direction:column;box-shadow:0 8px 24px rgba(0,0,0,0.3)}
.modal-header{background:var(--ibm-gray-100);color:#fff;padding:14px 18px;display:flex;justify-content:space-between;align-items:center}
.modal-header h3{margin:0;font-size:15px;font-weight:600}
.modal-close{appearance:none;background:transparent;border:none;color:#fff;font-size:22px;cursor:pointer;line-height:1;padding:4px 8px}
.modal-close:hover{background:var(--ibm-gray-80)}
.modal-body{padding:18px;overflow:auto;flex:1;background:#fff}
.modal-body pre{margin:0;font-family:'IBM Plex Mono',monospace;font-size:13px;white-space:pre-wrap;word-break:break-word;line-height:1.55}
.modal-meta{font-size:13px;color:var(--ibm-text-02);margin-bottom:12px;padding-bottom:12px;border-bottom:1px solid var(--border)}

@media (max-width:1100px){
  .fail-top{grid-template-columns:1fr}
  .fail-class,.fail-action{border-left:none;border-top:1px solid var(--border)}
  .fail-bottom{grid-template-columns:1fr}
  .fail-timeline{border-right:none;border-bottom:1px solid var(--border)}
  .grid{grid-template-columns:repeat(2,1fr)}
}
@media (max-width:640px){
  .wrap{padding:16px}
  .grid{grid-template-columns:1fr}
  .header{padding:16px}
}
</style>
</head>
<body>
<div class="header">
  <div style="display:flex;align-items:center;gap:14px">
    <svg width="36" height="36" viewBox="0 0 32 32" aria-hidden="true"><path fill="#0f62fe" d="M2 2h28v28H2z"/><path fill="#fff" d="M10 10h3v12H10zM15 10h3l4 6V10h3v12h-3l-4-6v6h-3z"/></svg>
    <div>
      <h1>IBM Storage Ceph <span>— TRC Analysis</span></h1>
      <p>Job <b>{{ build.job }}</b> · Build <b>#{{ build.number }}</b> · Version <b>{{ build.version or '—' }}</b><br>{{ generated_at }} · Classification: Product / Environment / Script</p>
    </div>
  </div>
  {% if reruns %}<p style="margin-top:10px;font-size:13px;background:#fff8e1;color:#161616;padding:8px 12px;display:inline-block">Reruns triggered: {{ reruns|length }} — {{ reruns[0].queue_url if reruns[0].queue_url else '' }}</p>{% endif %}
</div>
<div class="wrap">

<div class="grid">
  <div class="card kpi-card"><div class="kpi-label">Total Failures</div><div class="kpi">{{ summary.total_failures }}</div><div class="kpi-label">Tests with FAIL status</div></div>
  <div class="card kpi-card product"><div class="kpi-label">Product</div><div class="kpi" style="color:var(--product)">{{ summary.by_category.product or 0 }}</div><div class="kpi-label">{{ summary.by_subreason.regression or 0 }} regression · needs PR triage</div></div>
  <div class="card kpi-card env"><div class="kpi-label">Environment</div><div class="kpi" style="color:var(--ibm-gray-80)">{{ summary.by_category.environment or 0 }}</div><div class="kpi-label">auto-rerun · repo / image / infra</div></div>
  <div class="card kpi-card script"><div class="kpi-label">Script</div><div class="kpi" style="color:var(--script)">{{ summary.by_category.script or 0 }}</div><div class="kpi-label">{{ summary.new_tests|length if summary.new_tests is defined else 0 }} new tests · git history</div></div>
</div>

{% if manifest %}
<div class="card" style="margin-bottom:24px">
  <div class="kpi-label">Build Manifest <span style="text-transform:none;font-weight:400;color:var(--ibm-text-02)">— images & repos diff</span></div>
  <div style="margin-top:10px;font-size:14px;color:var(--ibm-text-02)">
    Channel: <b style="color:var(--ibm-text-01)">{{ manifest_channel }}</b> · Version: <b style="color:var(--ibm-text-01)">{{ manifest_version }}</b>
    {% if prev_version %} · Prev: <b>{{ prev_version }}</b>{% endif %}
  </div>
  {% if image_diff %}
  <div style="margin-top:12px">
    <div class="kpi-label">Image Diff (curr vs prev)</div>
    <div style="font-size:13px;margin-top:8px">
      {% for k,v in image_diff.items() %}
      <div style="padding:6px 0;border-bottom:1px solid var(--border)"><b>{{k}}</b>: <span style="color:var(--ibm-text-02)">{{v.from or '—'}}</span> → <span style="color:var(--ibm-text-01)">{{v.to}}</span></div>
      {% endfor %}
    </div>
  </div>
  {% endif %}
</div>
{% endif %}

<div class="section-head">
  <div>
    <h2 class="section-title">Failure breakdown</h2>
    <p class="section-sub">{{ summary.total_failures }} failing tests · click stacktrace for full .err · timeline opens per-build logs</p>
  </div>
  <div class="hint">Tip: use filters to focus Product vs Script. Evidence beyond the first lines expands on demand.</div>
</div>

<div class="filters" id="filters">
  <button type="button" class="filt active" data-filter="all" onclick="filterFails(this)">All</button>
  <button type="button" class="filt" data-filter="product" onclick="filterFails(this)">Product</button>
  <button type="button" class="filt" data-filter="script" onclick="filterFails(this)">Script</button>
  <button type="button" class="filt" data-filter="environment" onclick="filterFails(this)">Environment</button>
</div>

<div class="fail-list" id="failList">
{% for c in classifications %}
  {% set parts = c.test_name.split('/') %}
  {% set suite = parts[0] if parts|length > 1 else '' %}
  {% set leaf = parts[1] if parts|length > 1 else c.test_name %}
  <article class="fail-card" data-category="{{ c.category.value }}">
    <div class="fail-top">
      <div class="fail-main">
        {% if suite %}<div class="test-suite">{{ suite }}</div>{% endif %}
        <div class="test-name">{{ leaf }}</div>
        <div class="test-meta">confidence {{ "%.0f"|format(c.confidence*100) }}%{% if c.subreason %} · {{ c.subreason.value }}{% endif %}</div>
        {% if c.trace_src or c.log_snippet or c.log_url %}
        <a href="{{ c.log_url or '#' }}" class="log-link" data-trace-src="{{ c.trace_src|e }}" data-title="{{ c.test_name|e }}" data-log-url="{{ c.log_url|e }}" {% if c.log_snippet and not c.trace_src %}data-full="{{ c.log_snippet|e }}"{% endif %} onclick="return openTrace(this)" {% if c.log_url %}target="_blank"{% endif %}>View full stacktrace →</a>
        {% endif %}
      </div>
      <div class="fail-class">
        <div class="class-stack">
          <span class="badge badge-{{ c.category.value }}">{{ c.category.value }}</span>
          {% if c.subreason %}<span class="badge badge-sub">{{ c.subreason.value }}</span>{% endif %}
          {% if c.is_new_test %}<span class="bx--tag bx--tag--blue">NEW TEST</span>{% endif %}
          {% if c.rerun_triggered %}<span class="bx--tag bx--tag--orange">RERUN</span>{% endif %}
          {% if c.owner %}<div class="owner">owner<br>{{ c.owner }}</div>{% endif %}
        </div>
      </div>
      <div class="fail-action">{{ c.suggested_action }}</div>
    </div>
    <div class="fail-bottom">
      <div class="fail-timeline">
        {% set has_last_pass = namespace(has=false) %}
        {% for h in c.history_timeline %}{% if h.last_pass %}{% set has_last_pass.has = true %}{% endif %}{% endfor %}
        <div class="col-label">History timeline <span style="font-weight:400;text-transform:none;letter-spacing:0">{% if has_last_pass.has %}(last 6 + last PASS){% else %}(last real runs){% endif %}</span></div>
        {% if c.history_timeline is defined and c.history_timeline %}
          <div class="timeline-stack">
            {% for h in c.history_timeline %}
              {% set st = (h.status or '')|upper %}
              {% set ver = h.version or h.build or '—' %}
              {% set cls = 'tl-pass' if st == 'PASS' else 'tl-fail' if st == 'FAIL' else 'tl-na' %}
              {% if h.last_pass %}{% set cls = cls + ' tl-last-pass' %}{% endif %}
              {% if h.log_url %}
              <a href="{{ h.log_url }}" target="_blank" class="tl-item {{ cls }}" title="{% if h.last_pass %}Last known PASS — {% endif %}{{ ver }} · {{ st }} · {{ h.date }}">
                <span>{{ ver }}{% if h.last_pass %}<span class="tl-tag">LAST PASS</span>{% endif %}</span>
                <span>{{ st }} ↗</span>
              </a>
              {% else %}
              <span class="tl-item {{ cls }}" title="{% if h.last_pass %}Last known PASS — {% endif %}{{ ver }} · {{ st }} · {{ h.date }}">
                <span>{{ ver }}{% if h.last_pass %}<span class="tl-tag">LAST PASS</span>{% endif %}</span>
                <span>{{ st }}</span>
              </span>
              {% endif %}
            {% endfor %}
          </div>
          {% if c.history_pass_rate is not none %}
            <div class="timeline-legend">pass {{ "%.0f"|format(c.history_pass_rate*100) }}% · {{ c.history_total_runs }} runs in window{% if not has_last_pass.has %} · <b>no prior PASS in available logs</b>{% endif %}</div>
          {% endif %}
        {% else %}
          <div style="font-size:13px;color:var(--ibm-text-02)">No history</div>
        {% endif %}
      </div>
      <div class="fail-evidence">
        <div class="col-label">Evidence / suspect PRs</div>
        <div class="evidence">
          {% for e in c.evidence %}
            <div class="ev-item{% if loop.index > 3 %} ev-more{% endif %}">{{ e }}</div>
          {% else %}
            <div class="ev-item" style="color:var(--ibm-text-02)">No evidence captured</div>
          {% endfor %}
          {% if c.evidence|length > 3 %}
          <button type="button" class="ev-toggle" onclick="toggleEvidence(this)">Show {{ c.evidence|length - 3 }} more →</button>
          {% endif %}
        </div>
        {% if c.suspect_prs %}
        <div class="pr-block">
          <div class="col-label">Suspect PRs</div>
          {% for pr in c.suspect_prs %}
          <div class="pr">
            <a href="{{ pr.url }}" target="_blank">{{ 'cephci' if pr.source=='cephci' else 'ceph' }}#{{ pr.number }}</a>
            <span class="bx--tag {% if pr.source=='cephci' %}bx--tag--orange{% else %}bx--tag--blue{% endif %}" style="margin-left:6px">{{ pr.source or 'ceph' }} · {{ pr.component }} · {{ "%.0f"|format(pr.confidence*100) }}%</span>
            <div style="color:var(--ibm-text-02);margin-top:2px">{{ pr.title[:100] }}</div>
            {% if pr.files_hint %}<div class="pr-hint">{{ pr.files_hint }}</div>{% endif %}
          </div>
          {% endfor %}
        </div>
        {% endif %}
      </div>
    </div>
  </article>
{% else %}
  <div class="card" style="text-align:center;padding:40px;color:var(--ibm-text-02)">No failures — all green</div>
{% endfor %}
</div>

{% if reruns %}
<div class="rerun">
  <b>Reruns</b> — {{ reruns|length }} rerun(s) triggered for environment/flaky failures.
  {% for r in reruns %}
  <div style="margin-top:8px;font-size:14px">Job <b>{{ r.job }}</b> build {{r.build}} → <a href="{{r.queue_url}}">{{r.queue_url}}</a> — tests: <code>{{r.tests}}</code></div>
  {% endfor %}
</div>
{% endif %}

<div class="footer">
  cephci-trace {{ version }} · Generated {{ generated_at }} · IBM Storage Ceph ·
  <a href="https://github.com/red-hat-storage/cephci">cephci</a> ·
  <a href="https://github.com/ceph/ceph">ceph</a> ·
  <a href="https://github.com/ibmstorage/ceph-qe-jenkins">ceph-qe-jenkins</a> ·
  <a href="trace.json">trace.json</a>
</div>
</div>

<div id="traceModal" class="modal-overlay" onclick="if(event.target===this) closeTrace()">
  <div class="modal" role="dialog" aria-modal="true">
    <div class="modal-header">
      <h3 id="traceTitle">Full Stack Trace</h3>
      <button class="modal-close" onclick="closeTrace()" aria-label="Close">×</button>
    </div>
    <div class="modal-body">
      <div id="traceMeta" class="modal-meta"></div>
      <pre id="traceContent"></pre>
      <div style="margin-top:14px;display:flex;gap:8px">
        <button onclick="copyTrace()" style="appearance:none;background:var(--ibm-blue);color:#fff;border:none;padding:10px 16px;font-size:13px;font-weight:600;cursor:pointer">Copy</button>
        <button onclick="closeTrace()" style="appearance:none;background:#fff;border:1px solid var(--border);padding:10px 16px;font-size:13px;cursor:pointer">Close</button>
      </div>
    </div>
  </div>
</div>
<script>
function openTrace(el){
  const title = el.getAttribute('data-title') || 'Stacktrace';
  const logUrl = el.getAttribute('data-log-url') || '';
  const src = el.getAttribute('data-trace-src') || '';
  const inline = el.getAttribute('data-full') || '';
  document.getElementById('traceTitle').textContent = title + ' — Full Trace';
  document.getElementById('traceContent').textContent = 'Loading full log…';
  document.getElementById('traceMeta').textContent = 'Loading…';
  document.getElementById('traceModal').classList.add('open');
  document.body.style.overflow='hidden';
  const show = (text, note) => {
    const body = text || '(empty log)';
    let meta = (note || 'Full log') + ' · ' + body.length + ' chars';
    if (logUrl) meta += ' · <a href="'+logUrl+'" target="_blank">Open source .err ↗</a>';
    document.getElementById('traceMeta').innerHTML = meta;
    document.getElementById('traceContent').textContent = body;
  };
  if (src) {
    fetch(src).then(r => { if (!r.ok) throw new Error('HTTP '+r.status); return r.text(); })
      .then(t => show(t, 'Complete .err'))
      .catch(err => {
        if (inline) show(inline, 'Inline fallback ('+err.message+')');
        else if (logUrl) show('Could not load local copy. Use Open source .err ↗', 'Fetch failed');
        else show('Failed to load log: '+err.message, 'Error');
      });
  } else if (inline) show(inline, 'Captured log');
  else if (logUrl) show('No local copy — open source log link above.', 'External log');
  else show('(no log available)', 'Missing');
  return false;
}
function closeTrace(){
  document.getElementById('traceModal').classList.remove('open');
  document.body.style.overflow='';
}
function copyTrace(){
  const t=document.getElementById('traceContent').textContent;
  navigator.clipboard.writeText(t).then(()=>{const b=document.activeElement;b.textContent='Copied!';setTimeout(()=>b.textContent='Copy',1500)});
}
function toggleEvidence(btn){
  const root = btn.closest('.evidence');
  const hidden = root.querySelectorAll('.ev-more');
  const open = btn.dataset.open === '1';
  hidden.forEach(el => { el.style.display = open ? 'none' : 'block'; });
  btn.dataset.open = open ? '0' : '1';
  btn.textContent = open ? ('Show ' + hidden.length + ' more →') : 'Show less ↑';
}
function filterFails(btn){
  document.querySelectorAll('.filt').forEach(b => b.classList.remove('active'));
  btn.classList.add('active');
  const f = btn.dataset.filter;
  document.querySelectorAll('.fail-card').forEach(card => {
    card.style.display = (f === 'all' || card.dataset.category === f) ? '' : 'none';
  });
}
document.addEventListener('keydown', e => { if (e.key === 'Escape') closeTrace(); });
</script>
</body>
</html>
""")


class HTMLReporter:
    def render(self, result: ClassificationResult, extra: dict | None = None, output_dir: str | pathlib.Path | None = None) -> str:
        extra = extra or {}
        out = pathlib.Path(output_dir) if output_dir else None
        if out:
            out.mkdir(parents=True, exist_ok=True)
            traces = out / "traces"
            traces.mkdir(exist_ok=True)
            for i, c in enumerate(result.classifications):
                if not c.log_snippet:
                    # reuse existing trace file if present
                    existing = out / f"traces/{i:03d}.txt"
                    if existing.exists() and not c.trace_src:
                        c.trace_src = f"traces/{i:03d}.txt"
                    continue
                rel = f"traces/{i:03d}.txt"
                (out / rel).write_text(c.log_snippet, errors="replace")
                c.trace_src = rel
        html = HTML_TMPL.render(
            build=result.build_info,
            generated_at=result.generated_at,
            summary=result.summary(),
            classifications=result.classifications,
            reruns=result.reruns,
            version=extra.get("version", "0.1.0"),
            manifest=extra.get("manifest"),
            manifest_channel=extra.get("manifest_channel", "nightly"),
            manifest_version=extra.get("manifest_version", ""),
            prev_version=extra.get("prev_version", ""),
            image_diff=extra.get("image_diff"),
        )
        if out:
            (out / "index.html").write_text(html)
            (out / "report.html").write_text(html)
        return html
