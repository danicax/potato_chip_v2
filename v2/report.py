"""Audit the measured design and render a self-contained local engineering dashboard."""
import argparse
from hashlib import sha256
from html import escape
import json
from pathlib import Path
from .physical import ROOT, audit, digest, fixed_rtl, NAMES
from .qualify import model_inputs
from .sim import RTL

EVIDENCE=ROOT/"evidence"


def need(ok,reason):
    if not ok:
        raise ValueError(reason)


def read(name):
    return json.loads((EVIDENCE/(name+".json")).read_text())


def check_sources(mapping):
    for name,h in mapping.items():
        p=(ROOT/name).resolve()
        need(ROOT in p.parents and p.is_file() and digest(p)==h,"stale or absent input "+name)


def validate():
    check_sources(json.loads((ROOT/"reference.lock.json").read_text())["sha256"])
    q=read("qualification")
    check_sources(q["rtl"])
    need(q["complete"] and q["model"]==model_inputs() and q["design"]=="V2 legacy mode","incomplete application sweep")
    need(len(q["cases"])==len({(c["tier"],c["name"]) for c in q["cases"]})==327,"case coverage")
    need([g["groups"] for g in q["groups"]]==[1,2,3],"group coverage")
    final=q["groups"][-1]
    need(final["eligible"] and not final["mismatches"] and final["counts"]["required"]=={"pass":209}
         and final["counts"]["explicit"]=={"pass":7},"mandatory regression")
    for h in read("host"):
        check_sources(h["sources"])
        need(h["directed"]["blocked"]["first_loss"]==25 and len(h["directed"]["free"]["records"])==5,"I-244")
    check_sources(read("noise")["sources"])
    b=read("baseline")
    check_sources(b["sources"])
    check_sources(b["v2"]["sources"])
    t=read("turnaround")
    need(t["rtl"]=={p.name:digest(p) for p in RTL} and t["full"] and t["judge_controls"]==12,"turnaround provenance")
    required={(v,k,j) for v in NAMES for k in (1,2,4)
              for j in ("echo","xor","state","register","lookup","mixed")
              if (v,j)!=("fused","mixed")}
    need(len(t["rows"])==len(required) and {(r["variant"],r["lanes"],r["job"]) for r in t["rows"]}==required,"turnaround coverage")
    for r in t["rows"]:
        need(r["frames"]==(1024 if r["lanes"]==4 else 8*r["lanes"]) and
             r["worst_observed"]<=r["worst_clocks"]<r["min_gap"],"missed deadline")
        if r["variant"]=="extended" and r["lanes"]==4 and r["job"]!="mixed":
            need(r["min_gap"]==r["max_gap"]==4 and r["worst_observed"]==3,"tight coverage")
    f=read("formal")
    need(f["rtl_sha256"]==digest(ROOT/"v2/rtl/reaction.sv") and
         f["harness_sha256"]==digest(ROOT/"formal/reaction.sv") and
         f["script_sha256"]==digest(ROOT/"formal/check.py") and f["complete"] and
         len(f["checks"])==7 and all(c["bounded"] and c["mutation_rejected"] for c in f["checks"].values()),"formal controls")
    need(audit(EVIDENCE/"physical.json",EVIDENCE/"physical-timing.json",EVIDENCE/"physical-windows.json")==15,"physical coverage")
    c=read("challenge")
    net,=(r for r in read("physical")["rows"] if r["architecture"]=="extended" and r["groups"]==3)
    windows=read("physical-windows")
    need(windows["netlist_sha256"]==c["gates"]["netlist_sha256"]==net["netlist_sha256"] and
         windows["checker_sha256"]==digest(ROOT/"physical/pin_windows.py"),"pin timing provenance")
    need(c["rtl_sha256"]==net["rtl_sha256"] and c["profile_sha256"]==digest(ROOT/"examples/tidal.json")
         and c["independent_frames"]==8 and c["variable_frames"]==512 and c["gates"]["frames"]==84,"new protocol coverage")
    protocol_checks(net)
    gate_checks(net)
    from physical import collect, loads, release, rebuild
    from formal import integrated
    from experiments import registered
    from experiments import registered_oe, oe_apps
    from physical import startup, oe_preflight, oe_review
    from physical import joint_grid, joint_repeat, margins
    oe_review.validate(read("oe-route"))
    margins.check_checkpoint(read("oe-margin"), read("oe-route"))
    joint_grid.validate(read("joint-grid-09"), read("hold-final")["stress"])
    # Includes the parent build checks and all placement trials.
    joint_repeat.validate(read("joint-repeat"))
    from physical import sram_clock
    sram_clock.validate(read("sram-clock-10"), read("joint-final")["stress"])
    from physical import sram_protect
    sram_protect.validate(read("sram-protection"))
    oe_preflight.validate(read("oe-preflight"))
    from v2 import profile_eval, sensor_alarms
    sensor_alarms.validate(read("sensor-alarms"), read("joint-final")["route"]["hashes"]["nl"])
    profile_eval.validate(read("fast-profiles"))
    registered_oe.validate(read("registered-oe"))
    startup.validate(read("startup"))
    oe_apps.validate(read("oe-applications"))
    rebuild.validate(read("rebuild"))
    loads.validate(read("loads"))
    release.validate(read("release"))
    integrated.validate(read("integrated"))
    registered.validate(read("registered"))
    collect.validate(read("route"),read("route-windows"))
    return net


def table(headers,rows):
    head="".join("<th>"+escape(h)+"</th>" for h in headers)
    body="".join("<tr>"+"".join("<td>"+escape(str(cell))+"</td>" for cell in row)+"</tr>" for row in rows)
    return '<div class="scroll"><table><thead><tr>'+head+'</tr></thead><tbody>'+body+'</tbody></table></div>'


def protocol_checks(net):
    loop=read("iteration")
    check_sources(loop["rtl"])
    candidates=loop["candidates"]
    selected=[r for r in candidates if not r["rejected"]]
    need(loop["complete"] and not loop["signoff"] and loop["frames"]==1920
         and loop["select_for_layout"]=="extended-g3" and len(candidates)==12
         and {(r["variant"],r["groups"]) for r in candidates}=={(v,g) for v in NAMES for g in (1,2,3)}
         and len(selected)==1 and selected[0]["rtl_sha256"]==net["rtl_sha256"],"layout selection")
    spi,ack,events=map(read,("spi","handshake","events"))
    for data in (spi,ack,events):
        check_sources(data["sources"])
    need(spi["hz"]==ack["hz"]==48_000_000 and len(spi["rows"])==64
         and sum(x["total"] for x in spi["rows"])==29696
         and sum(x["total"] for x in spi["aborts"])==960,"SPI coverage")
    need([x["fastest"]["completed"] for x in ack["rows"]]==[513]*3,"handshake coverage")
    need(events["equivalence"]["legacy_selectors_zero"] and not events["physical_signoff"]
         and events["map"]["rtl_sha256"]!=net["rtl_sha256"],"isolation of event experiment")
    need(len(events["spi"])==16 and {(x["mode"],x["period"],x["extra_idle"]) for x in events["spi"]}
         =={(m,p,d) for m in range(4) for p in (6,8) for d in (0,8)}
         and all(x["total"]==x["passed"]==1024 for x in events["spi"]),"event SPI coverage")
    need(len(events["abort_retry"])==4 and all(x["total"]==x["passed"]==60 for x in events["abort_retry"])
         and len(events["handshake"])==2 and all(x["fastest"]["completed"]==513 and
         x["fastest"]["status"]==3 and all(h["status"]==3 and not h["wire_failure"] for h in x["holds"])
         for x in events["handshake"]),"event recovery coverage")
    timing=read("events-timing")["rows"]["events-g3"]
    windows=read("events-windows")
    need(timing["netlist_sha256"]==events["map"]["netlist_sha256"]==windows["netlist_sha256"]
         and len(timing["corners"])==3 and set(timing["corners"])==set(windows["corners"])
         and windows["checker_sha256"]==digest(ROOT/"physical/pin_windows.py"),"event map provenance")


def experiment_tables():
    spi,ack,events=map(read,("spi","handshake","events"))
    corners=list(read("events-timing")["rows"]["events-g3"]["corners"].values())
    a='<h2>Next experiment · held requests and earlier shifts</h2>'
    a+='<p>A separate Extended build holds ACK until the request ends and can advance reply bits on capture. Its pre-layout checks still show negative hold slack and SRAM slew violations.</p>'
    a+=table(["Build","Groups","Logic µm²","Setup ns","Hold ns","Slew violations per corner"],[
        ["Events",3,f'{events["map"]["logic_um2"]:,.0f}',f'{min(x["setup_ns"] for x in corners):+.3f}',
         f'{min(x["hold_ns"] for x in corners):+.3f}',max(x["electrical_violations"] for x in corners)]])
    def count(rows):
        n=sum(x["total"] for x in rows)
        return f'{sum(x["passed"] for x in rows):,} / {n:,}' if n else "Builder refused"
    e='<h2>SPI across four clock modes</h2><p>One setup and hold clock required at every bit. Full bytes, four phases, no pause. Abort and retry used eight clocks per bit except for Events, which used six.</p>'
    scores=[]
    for name,label in (("s13","V1 optimized"),("firmware","V2 firmware · 1 lane"),
                       ("firmware4","V2 firmware · 4 lanes"),("rules","V2 local · 4 lanes"),("events","Events · 4 lanes")):
        if name=="events":
            rows,aborts=events["spi"],events["abort_retry"]
        else:
            rows,aborts=([x for x in spi[k] if x["design"]==name] for k in ("rows","aborts"))
        scores.append([label,*[count([x for x in rows if x["period"]==p and not x["extra_idle"]]) for p in (8,6)],count(aborts)])
    e+=table(["Design","8 clocks / bit","6 clocks / bit","Abort + retry"],scores)
    e+='<h2>Request and acknowledge</h2><p>One peer clock after each ACK edge. Ideal pull-up. The original V2 serial workaround raises a false abort and requires two copies of REQ.</p>'
    e+=table(["Build","Signal pads","Completed","Assert / release","Rate (M/s)","Status"],
             [[x["design"],x["required_signal_pads"],r["completed"],f'{r["worst_assert"]} / {r["worst_release"]}',
               f'{r["rate_hz"]/1e6:.1f}',"False abort" if r["serial_abort"] else "Clear"]
              for x in ack["rows"]+events["handshake"] for r in [x["fastest"]]])
    return a,e


def sensor_tables():
    s=read("sensor")
    check_sources(s["sources"])
    m=read("filter-map")
    sta=read("filter-timing")
    raw=sta["rows"]["filter-g3"]
    from experiments.sensor import filtered
    need(m["mapper_sha256"]==digest(ROOT/"experiments/filter_map.py")
         and m["rtl_sha256"]==s["rtl_sha256"]==sha256(filtered(fixed_rtl("extended",3)).encode()).hexdigest()
         and m["netlist_sha256"]==raw["netlist_sha256"] and m["macros"]==3
         and m["library_sha256"]==read("physical")["library_sha256"]
         and sta["constraints_sha256"]==digest(ROOT/"physical/mapped.tcl")
         and set(raw["corners"])==set(read("physical-windows")["corners"]),"sensor experiment provenance")
    need(s["hz"]==48_000_000 and len(s["cases"])==len({x["name"] for x in s["cases"]})==20
         and s["bypass_identical"]==1940 and len(s["counts"])==18,"sensor coverage")
    c=s["counts"]
    scores=[]
    for key,title in (("extended","Extended"),("filter","Filtered experiment")):
        need(c[key+"/clean/0"]=={"total":20,"failed":0},"clean sensor regression")
        for location,label in (("stable","Stable"),("edge","Near edge")):
            row=[title,label]
            for width in range(1,5):
                r=c[f"{key}/{location}/{width}"]
                need(r["total"]==240 and 0<=r["failed"]<=r["total"],"incomplete sensor sweep")
                row.append(str(r["failed"])+" / "+str(r["total"]))
            scores.append(row)
    guard=read("start-guard")
    check_sources(guard["sources"])
    original={x["name"]:x["sites_sha256"] for x in s["cases"]}
    need(guard["hz"]==s["hz"] and guard["rtl_sha256"]==m["rtl_sha256"] and guard["delay"]==5
         and len(guard["manifest"])==40 and len(guard["counts"])==18,"guard coverage")
    for sample,label in (("original","Guarded"),("holdout","Guarded · second draw")):
        sites={x["case"]:x["sites_sha256"] for x in guard["manifest"] if x["sample"]==sample}
        need(set(sites)==set(original) and (sites==original if sample=="original" else
             all(sites[k]!=original[k] for k in sites)),"wrong guard stimulus")
        need(guard["counts"][sample+"/clean/0"]=={"failed":0,"total":20},"guard clean regression")
        for location,place in (("stable","Stable"),("edge","Near edge")):
            row=[label,place]
            for width in range(1,5):
                r=guard["counts"][f"{sample}/{location}/{width}"]
                need(r["total"]==240 and 0<=r["failed"]<=240 and
                     (width==4 or r["failed"]==0),"short glitch guard regression")
                row.append(str(r["failed"])+" / "+str(r["total"]))
            scores.append(row)
    times=raw["corners"].values()
    a='<h2>Next experiment · four-sample input filter</h2><p>One image bit enables filtering on all seven pins after synchronization. Leaving it off preserved every captured byte across 1,940 sensor runs.</p>'
    a+=table(["Build","Groups","Logic µm²","Setup ns","Hold ns","Electrical violations per corner"],[
        ["Filtered",3,f'{m["logic_um2"]:,.0f}',f'{min(x["setup_ns"] for x in times):+.3f}',
         f'{min(x["hold_ns"] for x in times):+.3f}',max(x["electrical_violations"] for x in times)]])
    e='<h2>48 MHz sensor stress · failures by glitch width</h2>'
    e+='<p>All runs passed 20 clean sensor scripts. Guarded adds a firmware delay to the filtered build before confirming START. The smallest remaining drive margin fell from {} clocks to {} with the filter enabled. Each cell counts failed conversations out of 240. A four-clock pulse reaches the filter threshold.</p>'.format(
        s["minimum_clean_margin"]["extended"],s["minimum_clean_margin"]["filter"])
    e+=table(["Build","Injection","1 clock","2 clocks","3 clocks","4 clocks"],scores)
    return a,e


def gate_checks(net):
    from . import gate_matrix
    matrix=read("gate-matrix")
    need(matrix["sources"]==gate_matrix.sources() and matrix["experimental_options_enabled"] is False,
         "wrong gate replay sources or profile")
    hashes={"extended":net["netlist_sha256"],"events":read("events")["map"]["netlist_sha256"],
            "filter":read("filter-map")["netlist_sha256"]}
    need(set(matrix["results"])==set(hashes) and len(set(hashes.values()))==3,"incomplete gate matrix")
    stim=sha256(b"".join(w.stream for w in gate_matrix.inputs())).hexdigest()
    for name,r in matrix["results"].items():
        need(r["netlist_sha256"]==hashes[name] and r["stimulus_sha256"]==stim
             and r["frames"]==568 and r["clocks"]==133693,"wrong gate matrix data for "+name)


def uncertainty_table():
    from physical.margins import point
    data = read("oe-margin")
    rows = []
    for bp, cases in ((500, (250, 275, 286, 287, 300, 310, 350, 555, 556, 600)),
                      (600, (250, 300)), (750, (250, 300)), (1000, (250, 300))):
        for ps in cases:
            hold = point(data, "fast", ps, bp)["hold"]
            setup = point(data, "slow", ps, bp)["setup"]
            rows.append([f"{bp/100:g}%", ps, f'{1000*hold["worst_ns"]:+.2f}', hold["violations"],
                         f'{1000*setup["worst_ns"]:+.2f}', setup["violations"]])
    html = '<h2>Clock uncertainty and delay variation</h2>'
    html += '<p>Checkpoint 08 uses 250 ps of clock uncertainty and ±5% delay variation. The other rows deliberately stress the layout. OpenSTA checked the same 3,333 endpoints at each of three corners and returned to the original uncertainty after each sweep.</p>'
    html += table(["Variation", "Uncertainty ps", "Fast hold ps", "Hold failures",
                   "Slow setup ps", "Setup failures"], rows)
    return html


def joint_tables():
    from physical.joint_review import minimum
    from physical.margins import point
    report, final = read("joint-trials"), read("joint-final")
    baseline, fine, repeat = read("hold-final"), read("joint-grid-09"), read("joint-repeat")
    a = '<h2>Checkpoint 10 · timing repairs</h2>'
    a += '<p>All four trials keep the same firmware, response latency and die size. The selection rule allows 1 ps of lost setup slack. It also requires positive slack at 310 ps uncertainty with ±5% variation and at 300 ps with ±6% variation.</p>'
    def candidate(name, area, stress, note):
        return [name, f"{area:.2f}", f'{1000*minimum(stress,250,500,"setup"):+.2f}',
                f'{1000*minimum(stress,250,500,"hold"):+.2f}', f'{1000*minimum(stress,300,600,"hold"):+.2f}',
                f'{1000*minimum(stress,310,500,"hold"):+.2f}', note]
    rows = [candidate("Checkpoint 09", 0, baseline["stress"], "Reference")]
    for trial in report["trials"]:
        chosen = trial["name"] == report["selected"]
        label = f'{len(trial["targets"])} cells' + (" · aligned" if trial["name"] == "aligned" else "")
        failed = point(trial["stress"], "fast", 310)["hold"]["violations"]
        note = "Selected" if chosen else "Setup loss >1 ps"
        if failed:
            note += f" · {failed} hold failures"
        rows.append(candidate(label, trial["extra_area_um2"], trial["stress"], note))
    winner, = [r for r in report["trials"] if r["name"] == report["selected"]]
    rows.append(candidate("After fill", winner["extra_area_um2"], final["stress"], "Reproduced"))
    a += table(["Trial", "Extra µm²", "Setup ps", "Hold ps", "Hold 300 ps / ±6%", "Hold 310 ps / ±5%", "Result"], rows)
    a += '<p>The last two trials have identical netlists. Moving two cells removed two measured couplings to the SRAM path and recovered 4.03 ps of setup slack. The first two timing columns use the release settings of 250 ps uncertainty and ±5% delay variation.</p>'
    e = '<h2>Checkpoint 10 · combined timing stress</h2>'
    e += '<p>At 300 ps of clock uncertainty, checkpoint 09 had six failing hold endpoints at ±6% delay variation. The new layout clears all six. Each row checks 3,333 endpoints at three corners with nominal wiring parasitics.</p>'
    series = []
    for bp in (500, 505, 510, 600, 605, 610, 615, 620):
        first, second = ((baseline["stress"], final["stress"]) if bp in (500, 600) else (fine, final["fine"]))
        before, after = [point(d, "fast", 300, bp)["hold"] for d in (first, second)]
        setup = point(second, "slow", 300, bp)["setup"]
        series.append([f"±{bp/100:.2f}%", before["violations"], after["violations"],
                       f'{1000*after["worst_ns"]:+.2f}', f'{1000*setup["worst_ns"]:+.2f}', setup["violations"]])
    e += table(["Variation", "09 hold failures", "10 hold failures", "10 hold ps",
                "10 setup ps", "10 setup failures"], series)
    e += '<p>At ±6.10% all three corners pass. At ±6.15% the first failing setup path starts in SRAM. These samples bound the observed limit at 300 ps of uncertainty.</p>'
    e += '<h2>Six original failures · 300 ps and ±6%</h2>'
    e += table(["Register", "09 hold ps", "10 hold ps", "10 setup ps"], [
        [f'_{a["target"]}_', f'{1000*a["hold_ns"]:+.2f}', f'{1000*b["hold_ns"]:+.2f}',
         f'{1000*b["setup_ns"]:+.2f}'] for a, b in zip(report["ranked"], final["paths"]) if a["hold_ns"] < 0])
    e += '<h2>Final layout and repeat run</h2>'
    e += table(["Check", "Coverage", "Result"], [
        ["Physical", f'{repeat["prechecks"]} prechecks per build', "LVS, antenna and power passed twice"],
        ["Matched placement", f'{report["placement"]["components"]:,} components', "Only two placements changed"],
        ["Timing", f'{len(repeat["sweeps"])} identical OpenSTA logs', "84 distinct conditions per layout"],
        ["Gate replay", f'{repeat["gates"]["frames"]} frames · {repeat["firmware"]["packets"]} SPI packets',
         "Same firmware outputs as checkpoint 09"],
        ["Pin timing", f'{len(repeat["traces"])} identical timed traces', "No unexpected pulses"],
        ["Reset", f'{len(final["cold"]["rows"])} cold starts', "First-edge safety and guard equivalence proved"]])
    e += '<p>Both runs used the same VM and PDK. Timing simulation covers clock and output paths. The full gate replay uses behavioral SRAM. Pads, external wiring and fabricated operation remain unverified.</p>'
    alarms = read("sensor-alarms")
    e += '<h2>Sensor alarm bits · live open-drain bus</h2>'
    e += '<p>The original seven checks ask for 0x0191. The default image programs 0xE191, which sets all three alarm bits. Both encode the same temperature. We retained the seven original failures and tested each alarm setting separately.</p>'
    alarm_rows = []
    for flags in range(8):
        results = [r for r in alarms["rows"] if r["flags"] == flags]
        alarm_rows.append([f"{flags:03b}" + (" · default" if flags == 7 else ""),
                           f'0x{results[0]["word"]:04X}', f"{len(results)} / 7",
                           f'{sum(r["original"] for r in results)} / 7', sum(r["rejected"] for r in results)])
    e += table(["Alarms", "Word read", "Matching profile", "Original expectation", "Wrong words rejected"],
               alarm_rows)
    e += (f'<p>RTL and zero-delay gates agreed after the first reset edge in a {alarms["clocks"]:,}-clock run. '
          f'Each of seven one-bit address errors was followed by a read at the correct address. '
          f'All {alarms["probes"]} status checks passed across eight image loads. SRAM is behavioral.</p>')
    return a, e


def hold_tables():
    from physical.margins import point
    trials, final = read("hold-comparison"), read("hold-final")
    names = {"hold50": "4 delays", "hold60": "22 delays", "balanced": "21 delays + buffer"}

    def timing(label, area, corners, state):
        setup = 1000*min(t["setup_ns"] for t in corners.values())
        hold = 1000*min(t["hold_ns"] for t in corners.values())
        return [label, f"{area:.2f}", f"{setup:+.3f}", f"{hold:+.3f}", state]

    rows = [timing("Checkpoint 08", 0, read("oe-route")["route"]["corners"], "Reference after fill")]
    for trial in trials["trials"]:
        name = trial["name"]
        state = "Selected for fill" if name == trials["selected"] else "Over setup budget"
        rows.append(timing(names[name], trial["extra_area_um2"], trial["timing"], state))
    winner, = [r for r in trials["trials"] if r["name"] == final["selected"]]
    rows.append(timing(names[winner["name"]], winner["extra_area_um2"], final["route"]["corners"],
                       "Verified after fill"))
    a = '<h2>Checkpoint 09 · hold margin at 48 MHz</h2><p>Four added delays improved hold slack by 41.6% with the same firmware and first-bit latency. The three trials each start from checkpoint 08 before fill. The selection rule requires more than 50 ps of hold slack and allows up to 1 ps of lost setup slack. Area counts added cells only.</p>'
    a += table(["Layout", "Extra µm²", "Setup ps", "Hold ps", "Result"], rows)
    a += '<p>The larger edits bought more hold margin. A smaller buffer on the SRAM path recovered most of the setup loss, but still missed the 1 ps budget.</p>'
    e = '<h2>Four-delay layout · checks after fill</h2>'
    e += '<p>At 300 ps of uncertainty, the edit clears all four failing hold paths. Another 10 ps breaks timing. Combining 300 ps with wider delay variation also exposes failures. The release setting stays at 250 ps and ±5%.</p>'
    rows = []
    for ps, bp in ((250, 500), (300, 500), (310, 500), (350, 500), (250, 600), (300, 600)):
        old, new = [point(data, "fast", ps, bp)["hold"] for data in (read("oe-margin"), final["stress"])]
        rows.append([ps, f"±{bp/100:g}%", f'{1000*old["worst_ns"]:+.2f}', old["violations"],
                     f'{1000*new["worst_ns"]:+.2f}', new["violations"]])
    e += table(["Uncertainty ps", "Variation", "08 hold ps", "08 failures", "09 hold ps", "09 failures"], rows)
    events = final["waveforms"]["rows"]
    e += table(["Check", "Coverage", "Result"], [
        ["Layout and power", f'{final["supply_terminals"]} diode and added cell supply pins',
         f'LVS matched · {final["route"]["prechecks"]} prechecks passed'],
        ["Signal wiring", f'{final["connectivity"]["terminals"]:,} functional terminals', "Preserved"],
        ["Reset and disable", f'{len(final["cold"]["rows"])} cold starts · two guards',
         "First-edge reset and binary equivalence proved"],
        ["Gate replay", f'{final["gates"]["frames"]} frames · {final["firmware"]["packets"]} SPI packets',
         f'{final["firmware"]["requests"]} handshakes · firmware outputs matched'],
        ["Timed pin replay", f'{sum(r["events"] for r in events):,} event times checked',
         f'{min(r["minimum_gap_ps"] for r in events)} ps minimum observed data lead'],
        ["Load and skew", f'{len(final["loads"]["rows"])} corner and load combinations',
         "350 ps margin through 12 fF · heavy-load failure reproduced"]])
    repeat = read("hold-rebuild")
    e += '<h2>Four-delay layout · clean rebuild</h2>'
    e += table(["Compared with the first run", "Result"], [
        ["Edited database and five final design files", "Byte-identical"],
        ["Mask, wiring parasitics and three delay files", "Only date fields differed"],
        ["Timing stress", f'{len(repeat["sweeps"])} identical OpenSTA logs · 48 conditions'],
        ["Functional behavior", f'{len(repeat["traces"])} identical pin traces · firmware output matched']])
    e += '<p>The repeat used the fresh checkpoint 08 database on the same VM and PDK. Full gate replay uses behavioral SRAM. Timing simulation covers the clock and output paths. External loads and board timing still need measurements.</p>'
    return a, e


def sram_tables():
    from physical import joint_review, margins, sram_clock
    baseline = read("joint-final")["stress"]
    results = read("sram-trials")
    labels = dict(parent="Checkpoint 10", down="Outbound", up="Return", both="Both")
    controls = dict(name="parent", cap_ff=results["cap_ff"], stress=baseline, moves={})
    designs, checks = [], []

    def slack(record, uncertainty, bp, edge):
        return f'{1000*joint_review.minimum(record, uncertainty, bp, edge):+.2f}'

    for row in [controls, *results["trials"]]:
        name = labels[row["name"]]
        if row["name"] == results["repair_seed"]:
            name += " · delay trial seed"
        stress = row["stress"]
        designs.append([name, len(row["moves"]),
                        *[f'{sum(row["cap_ff"][k].values()):.2f}' for k in ("down", "up")],
                        slack(stress, 250, 500, "setup"), slack(stress, 250, 500, "hold")])
        setup = margins.point(stress, "slow", 300, 750)["setup"]
        hold = margins.point(stress, "fast", 300, 750)["hold"]
        checks.append([labels[row["name"]], slack(stress, 300, 750, "setup"), setup["violations"],
                       slack(stress, 300, 750, "hold"), hold["violations"]])
    a = '<h2>SRAM wiring · placement trials before fill</h2>'
    a += ('<p>All 47 paths with under 1 ns of setup margin in the reference report crossed the same two '
          'buffer chains. Each trial moves existing buffers between the memory blocks. Both gate netlists '
          'remain unchanged. Slack is measured at 48 MHz with 250 ps uncertainty and ±5% delay variation.</p>')
    a += table(["Placement", "Moved", "Outbound fF", "Return fF", "Setup ps", "Hold ps"], designs)
    e = '<h2>SRAM stress · 300 ps uncertainty and ±7.5% variation</h2>'
    e += table(["Placement", "Setup ps", "Slow setup failures", "Hold ps", "Fast hold failures"], checks)
    e += ('<p>Positive slack means the check passes. A placement chosen to test added delays is still '
          'experimental. The verified layout remains checkpoint 10.</p>')
    repair = read("sram-protection")
    stress = repair["stress"]
    verdict = "Passed before fill" if repair["qualified"] else "Failed before fill"
    a += '<h2>Added delays on short paths</h2>'
    a += table(["Test placement", "New delays", "Added cell area µm²", "Setup ps", "Hold ps", "Result"],
               [[labels[results["repair_seed"]], len(repair["ranked"]), f'{repair["area_um2"]:.2f}',
                 slack(stress, 250, 500, "setup"), slack(stress, 250, 500, "hold"), verdict]])
    e += '<h2>Delay trial · before fill</h2>'
    e += ('<p>One delay cell was inserted at each D input with less than 3 ps hold slack in the '
          'fast 300 ps / ±7.5% test. Every endpoint was retimed. The area and timing figures cover '
          'this experiment only.</p>')
    rows = []
    for uncertainty, variation in ((250, 500), (310, 500), (300, 600), (300, 750)):
        points = [margins.point(stress, corner, uncertainty, variation)
                  for corner in ("fast", "typ", "slow")]
        failed = sum(point[edge]["violations"] for point in points for edge in ("setup", "hold"))
        rows.append([uncertainty, f'±{variation/100:g}%', slack(stress, uncertainty, variation, "setup"),
                     slack(stress, uncertainty, variation, "hold"), failed])
    e += table(["Uncertainty ps", "Variation", "Setup ps", "Hold ps", "Failures across corners"], rows)
    e += ('<p>The delay cells cleared all six hold failures. Setup fell by 4.70 ps relative to the '
          'same placement without added delays. This exceeds the 1 ps screening budget, so this '
          'trial did not proceed to final layout verification.</p>')
    data = read("sram-clock-10")
    e += '<h2>Checkpoint 10 · clock sweep after fill</h2>'
    e += ('<p>Only the clock period changes. OpenSTA checks the same 3,333 endpoints at three corners '
          'with nominal wiring and fixed I/O constraints. The firmware target remains 48 MHz.</p>')
    rows = []
    for rate in sram_clock.MHZ:
        setup = sram_clock.worst(data, rate)
        rows.append([rate, f'{sram_clock.period(rate):.4f}', f'{1000*setup["worst_ns"]:+.2f}',
                     setup["violations"]])
    e += table(["MHz", "Period ns", "Worst setup ps", "Failures at limiting corner"], rows)
    return a, e


def registered_layout():
    data = read("oe-route")
    route, window, wave = data["route"], data["windows"], data["waveforms"]
    timing = []
    for key, spec in window["corners"].items():
        label = key.split("_")[0].title()
        prior = data["control"]["before"][key]
        corner = route["corners"]["nom_"+key]
        gap = min(p["turn_on_ns"] for p in spec["pins"])
        held = min(p["release_if_held_one_cycle_ns"] for p in spec["pins"])
        timing.append([label, f'{corner["setup_ns"]:+.4f}', f'{corner["hold_ns"]:+.4f}',
                       f'{prior["turn_on_ns"]:+.4f}', f'{gap:+.4f}', f'{held:+.4f}'])
    a = '<h2>Registered G3 · 48 MHz layout · checkpoint 08</h2><p>Three SRAMs in an 8 × 4 tile block. Fourteen registers drive seven data pins and seven enables. Only buffers and delays follow those registers. Timing below includes the routed clock tree and extracted wiring at a 6 fF load.</p>'
    a += table(["Corner", "Setup ns", "Hold ns", "Data first before repair (ns)",
                "Data first after repair (ns)", "Held release (ns)"], timing)
    a += '<p>Positive data-first margin means data settles before the pin drives. Release relies on retaining the data for one clock. External pad, multiplexer and board delays remain outside these margins.</p>'
    n = data["connectivity"]["terminals"]
    signals = data["chain"]["delta"]
    power = data["chain"]["power"]
    hold_paths = data["path_reports"]["nom_fast_1p32V_m40C"]["hold"]
    fw = data["firmware"]
    count = len(wave["rows"])
    coverage = wave["coverage"]["counts"]
    trials = count * wave["coverage"]["transitions"]
    e = '<h2>Registered G3 · checkpoint 08 checks</h2><p>The two earlier failures are retained as controls below. On the new layout, each simulated transition must also occur at the time calculated from individual cell and wire delays.</p>'
    e += table(["Check", "Coverage", "Result"], [
        ["Layout", "Routing, antenna, supply connectivity and LVS", f'{route["prechecks"]} / 10 Tiny Tapeout prechecks passed'],
        ["Timing paths", "1,000 setup and 1,000 hold paths at each corner", "All six worst slacks match the raw reports"],
        ["Fast-corner hold", f'{hold_paths["paths"]:,} reported paths',
         f'{hold_paths["below_50ps"]} below 50 ps · {hold_paths["below_100ps"]} below 100 ps'],
        ["Antenna repair", f'{len(signals["diodes"])} diodes on {signals["protected_nets"]} nets', "Zero reported violations"],
        ["Diode supplies", f'{power["diodes"]} diodes · {power["connected"]} supply terminals',
         f'{power["missing_before"]} disconnected before repair · {data["metrics"]["design__disconnected_pin__count"]} after'],
        ["Functional wiring", f'{n:,} terminals after diode insertion', "Preserved after timing and reset changes"],
        ["First reset edge", "Nine fresh four-state starts", "9 ambiguous before · 0 after"],
        ["Reset and disable proof", f'{data["proof"]["free_inputs"]:,} free binary inputs', "Two reset guards proved equivalent"],
        ["Final gate netlist", f'{data["gates"]["clocks"]:,} clocks', f'{data["gates"]["frames"]} protocol frames passed'],
        ["Firmware at gates", f'{fw["clocks"]:,} clocks', f'{fw["packets"]} SPI packets · {fw["requests"]} handshakes'],
        ["Timed output paths", "3 corners × 3 delay columns", f'{trials:,} simulations · no unexpected pulses'],
        ["START / forced release", "Subset of timed simulations",
         f'{coverage["startup"]*count:,} / {coverage["release"]*count:,} clean'],
        ["Delay cross-check", "Simulated events compared with path sums",
         f'{sum(r["events"] for r in wave["rows"]):,} exact matches'],
        ["Turn-on with changing data", "Smallest observed lead",
         f'{min(r["minimum_gap_ps"] for r in wave["rows"])} ps']])
    e += '<p>Full gate replays use behavioral SRAM and zero delay. Timed replay covers the clock tree and register-to-pin paths. Measurements on silicon remain open.</p>'
    repeat = read("oe-rebuild")
    e += '<h2>Checkpoint 08 · clean rebuild</h2><p>A fresh checkout ran from synthesis through mask generation on the same VM with the same PDK. This comparison applies to the original registered layout. The four-delay variant has a separate verification record.</p>'
    counts = repeat["routing"]["violations"]
    e += table(["Stage", "Repeated checks", "Result"], [
        ["Placement", f'{len(repeat["stages"])} databases and synthesized netlist', "Byte-identical"],
        ["Detailed routing", f'{len(counts)} pass counts · {counts[0]:,} → {counts[-1]} violations',
         "Same shorts · all cleared by detour"],
        ["Final design", "Functional and powered netlists · DEF · LEF · ODB", "Byte-identical"],
        ["Mask and delays", "GDS · SPEF · three SDFs", "Only date fields differed"],
        ["Physical checks", f'{repeat["prechecks"]} prechecks · three timing corners', "Same margins and controls"],
        ["Replay", f'{repeat["gates"]["frames"]} frames · {len(repeat["traces"])} timed traces',
         "Firmware output and all traces matched"]])
    e += '<h2>Checkpoint 08 · output load sweep</h2><p>Each load pair must pass at every corner. The skew column shows how much extra relative delay the digital model tolerated. The last two loads are stress tests.</p>'
    e += table(["Data fF", "Enable fF", "Data first (ps)", "Electrical violations", "Passing skew tests (ps)"],
               [[p["data_ff"], p["enable_ff"], f'{1000*p["turn_on_ns"]:+.1f}', p["violations"],
                 ", ".join(map(str, p["passing_skew_ps"])) or "None"] for p in data["loads"]["summary"]])
    options, stress = hold_tables()
    designs, tests = joint_tables()
    return designs + options + a, tests + stress + e + uncertainty_table()


def io_tables():
    data=read("registered-oe")
    s=read("startup")["summary"]
    sweep=data["sweep"]
    rows=sweep["scores"]
    best=sweep["selected"]
    names={"registered-oe-g3":"Unbuffered", "oe-0":"Mask buffers only",
           "oe-1":"1 delay / pin", "oe-2":"2 delays / pin", "oe-3":"3 delays / pin"}
    a='<h2>Registered data and enables</h2><p>Each pin has separate data and enable flip-flops. The smallest pre-layout option above the 350 ps target used two delays per enable. The routed design uses three to five, selected from extracted wire delays.</p>'
    a+=table(["Mapped design","Logic µm²","Setup ns","Hold ns","Electrical violations","Data first (ps)","Layout trial"],[
        [label,f'{data["area"]["logic_um2"]+rows[k]["cost_um2"]:,.0f}',f'{rows[k]["setup_ns"]:+.3f}',
         f'{rows[k]["hold_ns"]:+.3f}',rows[k]["violations"],f'{rows[k]["turn_on_ns"]*1000:+.1f}',
         "Selected" if k==best else "Higher cost" if rows[k]["eligible_for_layout"] else "Missed target"]
        for k,label in names.items()])
    a+='<p>All five maps use 3,089 flip-flops and three SRAMs. The selected map preserves 86,402 functional terminals. The delay target is an engineering choice. These estimates use an ideal clock.</p>'
    apps=read("oe-applications")["result"]
    counts=apps["counts"]
    suite=data["regressions"]
    b=suite["boundaries"]
    cuts=sum(r["cuts"] for r in suite["reloads"])
    active=sum(r["interrupts"] for r in suite["interrupts"])
    e='<h2>START and recovery regressions</h2><p>On the earlier Extended layout, preloading the reply pin as a firmware output can briefly enable that pin at START. No pulse appeared with the conflicting enable cleared. The registered layout was tested with the same conflicting preloads.</p>'
    e+=table(["Routed test","Observed","Affected pins","Peak width"],[
        ["Unexpected output enable",f'{s["pulses"]} pulses in {s["replays"]:,} trials',
         ", ".join(map(str,s["pins"])),f'{s["peak_ps"]:,} ps']])
    e+='<p>The timing tool now rejects conflicting preloads and two-clock filtered transfers. A filtered clock needs two consecutive stable samples even for a one-bit reply. Both RTL designs ran the same peer and interruption traces.</p>'
    e+=table(["Check","Scope","Outcome"],[
        ["Timing admission","128 width pairs and seven clock periods",f'{b["accepted"]:,} accepted · {b["rejected"]:,} rejected'],
        ["Accepted frames","Both bit orders and filter settings",f'{b["frames"]:,} passed per design'],
        ["Too-fast filtered clock","Ready status despite no drive",f'{b["detected_missing"]} observable failures detected'],
        ["Stale image settings","Watchdog, firmware budget and lane count","All three rejected · missed replies reproduced in RTL"],
        ["Interrupted image","87 byte boundaries × five recovery methods",f'{cuts} passed per design'],
        ["Live interruption","216 clocks × three stop methods × two filter settings",f'{active:,} passed per design'],
        ["Registered G3 applications",f'{apps["checked_clocks"]:,} clocks · {apps["checked_reads"]:,} host reads',
         f'{counts["required"]["pass"]} required · {counts["optional"]["pass"]} optional · {counts["explicit"]["pass"]} explicit alarms passed'],
        ["Ambiguous alarm cases","Contradictory reference expectations",f'{counts["ambiguous"]["fail"]} failures retained and excluded'],
        ["Selected gates","Zero delay with behavioral SRAM",f'{data["buffered_gates"]["frames"]} frames · {data["gate_handoffs"]["cases"]} handoffs'],
        ["Integrated induction","Unrestricted SRAM reads",f'{data["proof"]["assertions"]} assertions proved']])
    profiles=read("fast-profiles")["results"]["registered"]
    a+='<h2>Firmware options on both G3 designs</h2><p>Each image runs one protocol. Two independent groups cooperate on SPI. One watches selection while the other prepares the next output bit.</p>'
    a+=table(["Image","Image bytes","Latency","Operating conditions"],[
        ["SPI6",profiles["spi"][0]["bytes"],"3 or 4 clocks","8 MHz synchronous clock, no pauses"],
        *[["Filtered ACK" if r["filtered"] else "Fast ACK", r["bytes"], str(r["latency"])+" clocks",
            "Four samples per edge" if r["filtered"] else "Stable REQ until ACK"] for r in profiles["ack"]]])
    e+='<h2>Firmware protocols on both G3 designs</h2><p>Counts are per design. SPI6 deliberately fails the pause test. Use the serial engine for a pausing peer at a supported bit period.</p>'
    e+=table(["Test","Coverage","Result"],[
        ["SPI6", "4 modes, 256 commands, 4 offsets", f'{sum(r["clean"] for r in profiles["spi"]):,} passed'],
        ["Aborted SPI6 + retry", "15 cuts, no reset between packets", f'{sum(r["uninterrupted_retries"] for r in profiles["spi"]):,} pairs passed'],
        ["Clock pause control", "6 extra clocks after the command", f'{sum(r["paused_misses"] for r in profiles["spi"])} wrong replies in 128'],
        ["Two-wire ACK", "513 continuous requests per image", "No false serial abort"],
        ["ACK sustained", "65,540 clocks", "Held and released"],
        ["Filtered ACK", "Glitches during idle and active ACK", "1–3 clocks rejected · 4 clocks can trigger"]])
    reset=read("oe-preflight")
    e+='<h2>Cold reset at the floorplan stage</h2><p>Before routing, pins 0 and 4 showed unknown output enables on the first reset edge. The binary proof found no actual drive for any initial state. Two redundant reset gates removed the simulation ambiguity.</p>'
    e+=table(["Floorplan check","Observed"],[
        ["Four-state power-ups",f'{reset["original"]["cold"]["unknown_first"]} of 9 ambiguous before · {reset["repaired"]["cold"]["unknown_first"]} of 9 after'],
        ["Formal reset and guard equivalence",f'{reset["repaired"]["proof"]["free_inputs"]:,} unrestricted binary inputs · proved'],
        ["Peer trace",f'{reset["coverage"]["clocks"]:,} clocks · {reset["coverage"]["transitions"]:,} pin transitions'],
        ["Injected 400 ps delay on pin 0",f'{reset["synthetic"][1]["nonpositive"]} early enables detected · synthetic test']])
    return a,e


def release_tables():
    summary=read("release")["summary"]
    reg=read("registered")
    times=reg["timing"]["rows"]["registered-g3"]["corners"]
    base=next(r for r in read("physical")["rows"] if r["architecture"]=="extended" and r["groups"]==3)
    a='<h2>Data-only experiment · pre-layout</h2><p>The earlier Extended design switches between firmware and the reply engine at the data pin. In this experiment the next value was selected before the data register. All seven mapped data pins have one flip-flop each and no output mux.</p>'
    a+=table(["Build","Logic µm²","Flip-flops","Gate frames","Release assessment"],[
        ["Routed RTL · mapped area",f'{base["logic_um2"]:,.0f}',f'{base["flops"]:,}',read("route")["repaired"]["gates"]["frames"],"Pulse in timing replay"],
        ["Registered · pre-layout",f'{reg["area"]["logic_um2"]:,.0f}',f'{reg["area"]["flops"]:,}',
         reg["gates"]["frames"],"Clocked proof passed · superseded"]])
    a+=table(["Registered corner","Setup ns","Hold ns","Slew violations","Data before enable ns"],[
        [c.split("_")[0].title(),f'{m["setup_ns"]:+.3f}',f'{m["hold_ns"]:+.3f}',m["electrical_violations"],
         f'{min(p["turn_on_ns"] for p in reg["windows"]["corners"][c]["pins"]):+.4f}'] for c,m in times.items()])
    a+='<p>Pre-layout timing uses an ideal clock. This data-only experiment had hold and SRAM write-mask violations. The registered G3 layout above also registers the enables.</p>'
    e='<h2>Earlier Extended layout · release failure</h2><p>All 112 transitions passed at clock edges. The extracted output paths tell a different story between edges. This is a digital delay simulation with no external pad model.</p>'
    e+=table(["Affected pins","Conditions","Pulses / timed cases","Longest dip"],[
        [", ".join(map(str,summary["affected_pins"])),"High reply during STOP, reset or disable",
         f'{summary["failed"]} / {summary["simulations"]:,}',f'{summary["peak_width_ps"]} ps']])
    e+='<p>Normal deselection and low-bit releases showed no pulses in this sweep. The registered trial passed all 112 sampled releases. This data-only trial was superseded by the registered G3 layout.</p>'
    e+='<h2>Clocked proofs by induction</h2><p>One initial reset, one clock and arbitrary SRAM reads. The integrated checks cover the loader, pin control, data and enable behavior on clock edges.</p>'
    e+=table(["Scope","Assertions","Result","Deliberate fault"],[
        ["Earlier Extended RTL · complete top",6,"Proved","Stuck enable detected"],
        ["Data-only RTL · complete top",6,"Proved","Stuck enable detected"],
        ["Registered engine and port bank · fixed profile",4,"Proved","Bad clear and inverted reply detected"]])
    e+='<h2>Earlier Extended layout · load and skew</h2><p>Each row uses three extracted corners. Positive headroom measures how much later the data may arrive relative to output enable. This excludes pads, board wiring and any release pulse. The two highest loads are stress controls.</p>'
    e+=table(["Data fF","Enable fF","Worst corner","Pin","Turn-on ps","Passing skew tests (ps)"],[
        [r["data_ff"],r["enable_ff"],r["corner"].split("_")[0].title(),r["pin"],
         f'{1000*r["turn_on_ns"]:+.1f}',", ".join(map(str,r["passing_skew_ps"])) or "None"]
        for r in read("loads")["summary"]])
    return a,e


def route_tables():
    r=read("route")
    a='<h2>Earlier Extended layout · 48 MHz</h2><p>Same 8 × 4 footprint and firmware. The repair adds seven buffers and 36 delay cells. Timing includes the extracted wiring. Margins below are in ns.</p>'
    e='<h2>Earlier Extended layout · checks</h2><p>Independent KLayout precheck and extracted electrical checks are separate requirements. Pin ordering is measured at the digital boundary. Release assumes data holds for one clock.</p>'
    timing,checks=[],[]
    for key,label in (("original","First route"),("repaired","Repaired")):
        data=r[key]
        counts=data["counts"]
        for corner,cs in data["corners"].items():
            pins=next(m for m in data["pin_margins"] if "nom_"+m["corner"]==corner and m["domain"]=="all")
            timing.append([label,corner.split("_")[1].title(),f'{cs["setup_ns"]:+.4f}',f'{cs["hold_ns"]:+.4f}',
                           f'{pins["worst_turn_on_ns"]:+.4f}',f'{pins["worst_held_release_ns"]:+.4f}'])
        checks.append([label,f'{len(data["prechecks"])} / 10',data["gates"]["frames"],
            counts["route__drc_errors"],counts["design__lvs_error__count"],counts["route__antenna_violation__count"],
            *[counts["design__max_"+x+"_violation__count"] for x in ("slew","cap","fanout")]])
    a+=table(["Layout","Corner","Setup","Hold","Data before enable","Held release"],timing)
    e+=table(["Layout","Precheck","Gate frames","Routing errors","LVS errors","Antenna","Slew","Cap","Fanout"],checks)
    e+='<p>All 114,658 functional terminals match after treating the added buffers and delay cells as wires. The earlier Extended layout still exhibits the release pulse. Pad, board and silicon measurements remain open.</p>'
    rebuilt=read("rebuild")
    e+='<h2>Earlier Extended layout · clean rebuild</h2><p>New checkout on the same VM with the same PDK. The original electrical failure and the repaired layout both reproduced. All GDS, SPEF and SDF content matches after excluding date fields.</p>'
    e+=table(["Source","Matching stages","Gate frames","Timed releases","Repeated pulses"],[
        [rebuilt["commit"][:7],len(rebuilt["stages"]),rebuilt["gates"]["frames"],
         rebuilt["release"]["summary"]["simulations"],rebuilt["release"]["summary"]["failed"]]])
    return a,e


def render():
    net=validate()
    q=read("qualification")
    t=read("turnaround")
    p=read("physical")
    f=read("formal")
    c=read("challenge")
    b=read("baseline")
    noise=read("noise")
    timing=read("physical-timing")["rows"]
    designs=[]
    for row in p["rows"]:
        v,g=row["architecture"],row["groups"]
        times=timing[f"{v}-g{g}"]["corners"].values()
        designs.append([v.upper() if v=="s13" else v.title(),g,row["flops"],
                        f'{row["logic_um2"]:,.0f}',f'{row["estimated_total_um2"]:,.0f}',
                        f"{min(a['setup_ns'] for a in times):+.3f}",f"{min(a['hold_ns'] for a in times):+.3f}"])
    def latency(v,job):
        r=next((r for r in t["rows"] if r["lanes"]==4 and r["variant"]==v and r["job"]==job),None)
        return r["worst_observed"] if r else "—"
    a=table(["Design","Echo","XOR","Sum","Register","Lookup","Mixed"],
            [[v.title(),*[latency(v,j) for j in ("echo","xor","state","register","lookup","mixed")]] for v in NAMES])
    a+='<h2>How many groups fit the firmware?</h2>'+table(["Extended","Required","Unmapped","Explicit alarms","Optional","Clocks checked"],
        [[str(x["groups"])+(" group" if x["groups"]==1 else " groups"),str(x["counts"]["required"]["pass"])+" / 209",x["counts"]["required"].get("unsupported",0),
          x["counts"]["explicit"].get("pass",0),x["counts"]["optional"].get("pass",0),f'{x["checked_clocks"]:,}'] for x in q["groups"]])
    a+='<h2>Mapped area and timing</h2><p>Area in µm². Setup and hold are the worst slack in ns across three ideal-clock corners. Negative hold needs physical repair.</p>'
    a+=table(["Design","Groups","Flops","Logic","With SRAM","Setup","Hold"],designs)
    e=table(["Qualification","State","Evidence"],[
        ["Legacy workloads","Passed","209 / 209 required, 7 / 7 explicit initializations"],
        ["Concurrent workloads","Optional",str(q["groups"][-1]["counts"]["optional"].get("pass",0))+" / 104"],
        ["Original sensor inputs","7 failures retained","Default alarm bits are 111. The tests require 000."],
        ["Explicit sensor flags","Passed","56 live bus tests, all 392 wrong expectations rejected"],
        ["First-bit deadline","Passed","5,120 frames at gap 4 on Extended"],
        ["Host scheduling","Passed","4 records delivered and loss detected on clock 25"],
        ["Unfamiliar 13-bit frame","Passed","8 independent vectors, unchanged hardware"],
        ["Variable-length frames","Passed","512 transactions over 128 length pairs"],
        ["Mapped gate replay","Passed","568 frames × 3 netlists, common modes at zero delay"],
        ["Registered G3 layout","Passed","Three extracted corners, electrical limits, LVS, precheck and gate replay"],
        ["Conflicting pin preload","Passed","START hazard reproduced on earlier layout only"],
        ["Registered data and enable","Passed","Seven integrated properties proved. Hold positive at all three corners"],
        ["High reply on forced release","Passed","Zero dips on registered G3. Earlier layout had 168 in 1,008 cases"],
        ["Integrated formal checks","Proved","Six clocked properties on each top level with arbitrary SRAM reads"],
        ["Registered G3 rebuild","Matched","Checkpoint 08 reproduced from a clean checkout on the same VM"],
        ["Four-delay rebuild","Matched","Repeated from the rebuilt checkpoint 08 database, including timing stress"],
        ["Checkpoint 10 rebuild","Matched","Repeated from the rebuilt checkpoint 09 database, including 30 stress logs"],
        ["Earlier layout rebuild","Matched","Same VM and PDK. The independent run reproduced the forced-release pulses"],
        ["External timing","Open","Validate the actual pad, external mux and board"]])
    e+='<h2>Matched pin tests</h2><p>Worst first correct bit in chip clocks, measured at the same sample edges. Both trials share a digital clocked interface.</p>'
    e+=table(["Workload","V1","V1 optimized","V2 Extended"],[[j.title(),b["summary"][j]["worst_correct"],
        b["summary"][j+"_early"]["worst_correct"],b["v2"]["summary"][j]["worst_correct"]] for j in ("strobe","xor")])
    e+='<h2>Noise sensitivity</h2><p>60 MHz reference traffic. The four-sample filter is a separate testbench experiment. Failures include missed ACK deadlines.</p>'
    def score(d):
        return f'{d["passed"]:,} / {d["total"]:,}'
    e+=table(["Clocks per bit","Input path","Clean","Isolated spikes","Near an edge"],
        [[s["clocks_per_bit"],label,*[score(s[k][j]) for j in ("clean","alone","edge")]]
         for s in noise["suites"] for k,label in (("raw","Direct"),("external_filter","External filter"))])
    e+='<h2>Bounded properties</h2>'+table(["Property","Depth in clocks","Deliberate fault"],
        [[k.title(),v["depth"],"Detected"] for k,v in f["checks"].items()])
    arch,tests=experiment_tables()
    filter_arch,filter_tests=sensor_tables()
    route_arch,route_tests=route_tables()
    reply_arch,reply_tests=release_tables()
    io_arch,io_tests=io_tables()
    fresh, checks = registered_layout()
    placement, stress = sram_tables()
    a+=placement+fresh+io_arch+route_arch+reply_arch+arch+filter_arch
    e=stress+checks+'<h2>Application and architecture checks</h2>'+e+io_tests+reply_tests+route_tests+filter_tests+tests
    links=" · ".join(f'<a href="../evidence/{p.name}">{escape(p.stem)}</a>' for p in sorted(EVIDENCE.glob("*.json")))
    return (ROOT/"docs/template.html").read_text().replace("{{designs}}",a).replace("{{evals}}",e).replace(
        "{{sources}}",links).replace("{{frames}}",f'{t["frames"]:,}').replace("{{hash}}",read("oe-route")["route"]["variant"]["rtl_sha256"][:12])


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--check",action="store_true")
    args=parser.parse_args()
    page=render()
    dest=ROOT/"docs/report.html"
    if args.check:
        need(page==dest.read_text(),"refresh docs/report.html")
        print("Source and coverage checks passed. Physical acceptance remains separate.")
    else:
        dest.write_text(page)
