"""sci-core: one kernel, one profile per challenge.

Public surface used by the entry scripts:

    from kernel import runner, profiles
    runner.run_figure(profile, input_dir, out_dir, work_dir)

Units are PostScript points unless a key says ``_mm``.
"""

__version__ = "0.9.0"
