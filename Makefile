export PYTHONDONTWRITEBYTECODE := 1
export PYTHONPATH := .
export PATH := $(CURDIR)/.tools/oss-cad-suite/bin:$(PATH)
PY := python3 -B
JOBS ?= 3
.PHONY: check unit audit verify lab stress bench formal compare host challenge gates map dashboard images cycle bundle

check: unit audit
unit:
	$(PY) -m unittest discover -s tests
audit:
	$(PY) -m v2.physical audit
	$(PY) -m v2.report --check
lab:
	$(PY) -m v2.qualify --jobs $(JOBS) --output build/qualification.json
stress:
	$(PY) -m v2.noise --output build/noise.json
bench:
	$(PY) -m v2.bench --full --output build/turnaround.json
formal:
	$(PY) -m formal.check --output build/formal.json
compare:
	$(PY) -m v2.baseline --with-v2 --output build/baseline.json
host:
	$(PY) -m v2.host_check --output build/host.json
challenge:
	$(PY) -m v2.challenge --output build/challenge-rtl.json
map:
	$(PY) -m v2.physical sweep --jobs $(JOBS)
gates: map
	$(PY) -m v2.challenge --mapped --output build/challenge.json
verify: check formal host compare lab bench challenge stress
cycle: verify gates
dashboard:
	$(PY) -m v2.report
images:
	$(PY) -m v2.tool xor --output build/xor.bin
	$(PY) -m v2.tool examples/handler.asm --output build/handler.bin
	$(PY) -m v2.tool tidal --output build/tidal.bin
bundle:
	$(PY) -m v2.physical bundle build/route --name extended --groups 3
