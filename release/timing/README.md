# Checkpoint 10 timing inputs

The compressed OpenSTA delay files come from the selected post-fill layout. Each inflated file must match the digest in [joint-final.json](../../evidence/joint-final.json). The netlist is in [the release bundle](../checkpoint10). Run `make timed` at the repository root.

The two compressed Verilog files are unmodified IHP SG13CMOS5L simulation models, copyright 2024 IHP PDK Authors, distributed under the [Apache 2.0 license](../../physical/LICENSE). They retain their original notices. Their uncompressed digests match the models used by [the gate replay](../../evidence/gate-matrix.json).
