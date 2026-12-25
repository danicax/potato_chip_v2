"""An independently buildable candidate. The frozen routing inputs stay unchanged."""
from argparse import ArgumentParser
from pathlib import Path
from hashlib import sha256
import json
import subprocess
from v2 import handshake, physical, sim, spi_modes
from v2.report import need

WORK=sim.ROOT/"build/event-candidate"
BASE=sim.ROOT/"v2/rtl/reaction.sv"
PATCH=sim.ROOT/"experiments/events.patch"


def sources():
    WORK.mkdir(parents=True,exist_ok=True)
    extension=WORK/"reaction.sv"
    subprocess.run(["patch","-s","-f","-o",str(extension),str(BASE),str(PATCH)],check=True)
    return [extension if p==BASE else p for p in sim.RTL]


def enable(image, bit):
    if image[6:9]!=bytes((0x30,0,4)) or bit not in (103,104):
        raise ValueError("requires a V2 profile and a supported experimental bit")
    b=bytearray(image)
    b[9+bit//8] |= 1 << (bit%8)
    if bit==103:
        b[24]=0    # Hold until the qualifying edge reverses, no watchdog.
    return bytes(b)


def static_equivalence(extension):
    # For legacy profiles, tie both new selector inputs low in each RTL
    # and compare all outputs plus matching internal state via Yosys.
    for name,src in (("gold",BASE),("trial",extension)):
        text=src.read_text().replace("module reaction #",f"module {name} #")
        text=physical.once(text,"input wire [127:0] cfg,","input wire [127:0] config_in,")
        text=physical.once(text,"    localparam EXT", """    wire [127:0] cfg = {config_in[127:105],2'b00,config_in[102:0]};
    localparam EXT""")
        (WORK/(name+".sv")).write_text(text)
    script="""read_verilog -sv gold.sv trial.sv
proc; memory; opt_clean
equiv_make gold trial equiv
hierarchy -top equiv
equiv_simple -seq 2
equiv_induct -seq 3
equiv_status -assert
"""
    (WORK/"equiv.ys").write_text(script)
    with (WORK/"equiv.log").open("w") as log:
        subprocess.run(["yosys","-s","equiv.ys"],cwd=WORK,stdout=log,stderr=subprocess.STDOUT,check=True)
    need("Equivalence successfully proven" in (WORK/"equiv.log").read_text(),"equivalence incomplete")
    return {"legacy_selectors_zero":True,"script_sha256":sha256(script.encode()).hexdigest()}


def area(extension):
    folder=WORK/"map"
    folder.mkdir(exist_ok=True)
    design=physical.once(physical.fixed_rtl("extended",3),BASE.read_text(),extension.read_text())
    (folder/"project.sv").write_text(design)
    (folder/"map.ys").write_text(physical.SCRIPT)
    (folder/"cells.lib").write_bytes(physical.LIB.read_bytes())
    (folder/"abc.constr").write_text("set_driving_cell sg13cmos5l_buf_1\nset_load 10\n")
    with (folder/"map.log").open("w") as log:
        subprocess.run(["yosys","-s","map.ys"],cwd=folder,stdout=log,stderr=subprocess.STDOUT,check=True)
    return dict(physical.area(json.loads((folder/"stats.json").read_text())["design"],3),
                library_sha256=physical.digest(physical.LIB),rtl_sha256=physical.digest(folder/"project.sv"),
                netlist_sha256=physical.digest(folder/"mapped.v"))


def run(map_cells=False):
    rtl=sources()
    candidate=WORK/"reaction.sv"
    proof=static_equivalence(candidate)
    held=[]
    for name in ("extended","filtered"):
        code=enable(handshake.image(name),103)
        r=handshake.measure("held-"+name,rtl=rtl,code=code,secondary=False)
        need(r["fastest"]["status"]==3 and r["fastest"]["completed"]==513,"abort or missing ACK")
        need(all(row["status"]==3 and not row["wire_failure"] for row in r["holds"]),"early release")
        held.append(r)
    exe=handshake.compile_peer("extended",rtl=rtl)
    spi=[]
    for mode in range(4):
        for period in (6,8):
            for delay in (0,8):
                code=enable(spi_modes.program("rules",mode,period),104)
                r=spi_modes.run_mode("rules",mode,period,delay,exe=exe,img=code,all_values=True)
                need(r["passed"]==r["total"]==1024,"failed setup/hold")
                spi.append(r)
    aborted=[]
    for mode in range(4):
        code=enable(spi_modes.program("rules",mode,6),104)
        a=spi_modes.aborts("rules",mode,exe=exe,img=code,period=6)
        need(a["passed"]==a["total"]==60,"failed abort and retry")
        aborted.append(a)
    inputs=[*sim.RTL,sim.RAM,PATCH,Path(__file__),Path(spi_modes.__file__),Path(handshake.__file__),
            sim.ROOT/"tests/pins.cpp",sim.ROOT/"v2/builder.py"]
    result=dict(level="experimental integrated RTL on a separate netlist",sources={
        str(p.relative_to(sim.ROOT)):physical.digest(p) for p in inputs},reaction_sha256=physical.digest(candidate),
        equivalence=proof,handshake=held,spi=spi,abort_retry=aborted,physical_signoff=False)
    if map_cells:
        result["map"]=area(candidate)
    return result


if __name__=="__main__":
    parser=ArgumentParser()
    parser.add_argument("--map",action="store_true")
    parser.add_argument("--output",type=Path,default=WORK/"report.json")
    args=parser.parse_args()
    report=run(args.map)
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(report,indent=2)+"\n")
    print("SPI frames",sum(x["passed"] for x in report["spi"]),"handshake",report["handshake"][0]["fastest"])
