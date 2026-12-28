"""JSON reporter — trace.json compatible with Jenkins artifact."""
import json, pathlib
from ..models.classification import ClassificationResult

class JSONReporter:
    def dump(self, result: ClassificationResult, extra: dict|None=None) -> dict:
        data={
            "build": result.build_info,
            "generated_at": result.generated_at,
            "summary": result.summary(),
            "reruns": result.reruns,
            "failures": [
                {
                    "test": c.test_name,
                    "category": c.category.value,
                    "subreason": c.subreason.value if c.subreason else None,
                    "confidence": c.confidence,
                    "evidence": c.evidence,
                    "suspect_prs": c.suspect_prs,
                    "rerun_triggered": c.rerun_triggered,
                    "rerun_build": c.rerun_build,
                    "is_new_test": c.is_new_test,
                    "owner": c.owner,
                    "history_pass_rate": c.history_pass_rate,
                    "history_timeline": c.history_timeline,
                    "history_total_runs": c.history_total_runs,
                    "log_url": c.log_url,
                    "log_chars": len(c.log_snippet or ""),
                    "trace_src": c.trace_src,
                    "suggested_action": c.suggested_action,
                } for c in result.classifications
            ],
            "extra": extra or {},
        }
        return data

    def write(self, result: ClassificationResult, out_path: str|pathlib.Path, extra: dict|None=None) -> pathlib.Path:
        p=pathlib.Path(out_path)
        p.parent.mkdir(parents=True, exist_ok=True)
        data=self.dump(result, extra)
        p.write_text(json.dumps(data, indent=2))
        return p
