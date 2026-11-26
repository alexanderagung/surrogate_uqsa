# Surrogate diagnostic experiments

Non-production experiments that diagnose and independently validate the `max_ppf` (and `k_eff`)
surrogates. They never promote a model or change a quality gate automatically; transport (OpenMC)
runs only when a script is called explicitly without `--dry-run`.
See [max_ppf/README.md](max_ppf/README.md) for the scripts and the order in which they are used.
