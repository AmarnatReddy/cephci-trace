.PHONY: install test demo lint clean

install:
	pip install -e .[dev]

test:
	pytest -v --cov=cephci_trace

demo:
	@echo "== Offline demo with sample JUnit =="
	cephci-trace history --seed
	cephci-trace analyze --job cephci-bvt --build 395 --local-junit config/sample-junit.xml --output-dir reports/trace-395
	@echo "== Mock PR demo =="
	python3 scripts/demo_with_prs.py
	@echo "Open reports/trace-395/index.html and reports/trace-395-demo/index.html"

lint:
	ruff check .

clean:
	rm -rf reports .trace .cache __pycache__ .pytest_cache

jenkins-demo:
	@echo "Simulate Jenkins post stage locally"
	bash scripts/trigger_analysis.sh cephci-bvt 395
