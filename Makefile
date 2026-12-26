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
	$(PY) -m v2.challenge --mapped --map-report build/physical/results.json --output build/challenge.json
verify: check formal integrated registered-proof io-proof host compare io-apps-after-lab bench challenge stress protocols profile-eval boundary monitor position
# Exploratory runs regenerate their own reports instead of requiring the
# candidate to match the previous frozen checkpoint before it can be tested.
cycle: formal integrated registered-proof io-proof io-regression host compare io-apps-after-lab bench challenge stress protocols profile-eval gates boundary monitor position
	$(PY) -m v2.iterate --output build/iteration.json
.PHONY: shortlist
shortlist:
	$(PY) -m v2.iterate --archived --output build/iteration.json
dashboard:
	$(PY) -m v2.report
images:
	$(PY) -m v2.tool xor --output build/xor.bin
	$(PY) -m v2.tool examples/handler.asm --output build/handler.bin
	$(PY) -m v2.tool tidal --output build/tidal.bin
bundle:
	$(PY) -m v2.physical bundle build/route --name extended --groups 3

.PHONY: protocols events
protocols:
	$(PY) -m v2.spi_modes --output build/spi.json
	$(PY) -m v2.handshake --output build/handshake.json
events:
	$(PY) -m experiments.events --map --output build/events.json

.PHONY: sensor-stress sensor-map
sensor-stress:
	$(PY) -m experiments.sensor
	$(PY) -m experiments.start_guard
sensor-map:
	$(PY) -m experiments.filter_map

# Use the three fresh maps from "make map events sensor-map".
.PHONY: gate-matrix
gate-matrix:
	$(PY) -m v2.gate_matrix

.PHONY: integrated registered-proof registered-map registered-gates registered-report release
integrated:
	$(PY) -m formal.integrated
registered-proof:
	$(PY) -m experiments.registered prove
registered-map:
	$(PY) -m experiments.registered map
registered-gates: registered-map
	$(PY) -m experiments.registered gates
registered-report:
	$(PY) -m experiments.registered collect
release:
	@test -n "$(FINAL)" || { echo "Set FINAL to the repaired runs/wokwi/final directory"; exit 2; }
	$(PY) -m physical.release "$(FINAL)"

.PHONY: io-apps io-apps-after-lab
io-apps:
	$(PY) -m experiments.oe_apps --jobs $(JOBS)
# Require lab to finish writing and validating the vectors, even with make -j.
io-apps-after-lab: lab
	$(PY) -m experiments.oe_apps --reuse

.PHONY: startup io-regression io-proof io-map io-gates io-collect
startup:
	@test -n "$(FINAL)" || { echo "Set FINAL to the repaired runs/wokwi/final directory"; exit 2; }
	$(PY) -m physical.startup "$(FINAL)"
io-regression:
	$(PY) -m v2.io_regression
io-proof:
	$(PY) -m experiments.registered_oe proof
io-map:
	$(PY) -m experiments.registered_oe map
	$(PY) -m experiments.io_sweep prepare
# Requires the base and sweep STA reports from the prepared guest.
io-gates:
	$(PY) -m experiments.io_sweep collect
	$(PY) -m experiments.registered_oe gates
	$(PY) -m experiments.registered_oe buffered-gates
io-collect:
	$(PY) -m experiments.registered_oe collect

.PHONY: oe-bundle oe-reset oe-waveforms oe-preflight
OE_DEST ?= build/registered-route
oe-bundle:
	$(PY) -m physical.oe_bundle "$(OE_DEST)"
oe-reset:
	@test -f "$(FINAL)/nl/tt_um_lanes.nl.v" || { echo "Set FINAL to the registered runs/wokwi/final directory"; exit 2; }
	$(PY) -m physical.oe_reset "$(FINAL)/nl/tt_um_lanes.nl.v" build/oe-route/reset
oe-waveforms:
	@test -d "$(FINAL)/sdf" || { echo "Set FINAL to the registered runs/wokwi/final directory"; exit 2; }
	$(PY) -m physical.oe_waveforms "$(FINAL)" build/oe-route/waveforms
oe-preflight:
	@test -f "$(FLOORPLAN)" || { echo "Set FLOORPLAN to the step 13 gate netlist"; exit 2; }
	$(PY) -m physical.oe_preflight "$(FLOORPLAN)" build/oe-route/preflight

.PHONY: profile-images profile-eval
profile-images:
	$(PY) -m v2.fast_profiles build/fast-profiles/images
profile-eval: profile-images
	$(PY) -m v2.profile_eval

.PHONY: sensor-alarms
sensor-alarms:
	@test -f "$(FINAL)/nl/tt_um_lanes.nl.v" || { echo "Set FINAL to the checkpoint 10 runs/wokwi/final directory"; exit 2; }
	$(PY) -m v2.sensor_alarms "$(FINAL)/nl/tt_um_lanes.nl.v"

.PHONY: boundary loader-area release-check
boundary:
	$(PY) -m v2.boundary --check
loader-area:
	$(PY) -c 'from experiments.loader_guard import map_area; print(map_area())'
release-check:
	$(PY) -m physical.checkpoint_release


.PHONY: demo monitor position timed
demo:
	$(PY) -m v2.demo
	$(PY) -m v2.demo --move 63 63 63 63 5 -2 0
monitor:
	$(PY) -m v2.usb_eval --check
position:
	$(PY) -m v2.position --check
	$(PY) -m v2.last_bit --check
timed:
	$(PY) -m physical.timed_gls --check
	$(PY) -m physical.position_gls --check
	$(PY) -m v2.last_bit --timed --check

.PHONY: board-test board
board-test:
	$(PY) -m fpga.bench
board:
	$(PY) -m fpga.bench --route

.PHONY: blind blind-stress certificates
blind:
	$(PY) -m blind.run --check
blind-stress:
	$(PY) -m blind.stress
certificates:
	mkdir -p build/cert
	$(PY) -m v2.certify xor --board examples/board.json --output build/cert/xor.bin >build/cert/xor.json
	$(PY) -m v2.certify examples/handler.asm --board examples/board.json --output build/cert/handler.bin >build/cert/handler.json
	$(PY) -m v2.certify build/cert/handler.bin --board examples/board.json --verify evidence/certificates/handler.json
	$(PY) -m v2.certify build/cert/xor.bin --board examples/board.json --verify evidence/certificates/xor.json

.PHONY: interop
interop:
	$(PY) -m interop.run --check
