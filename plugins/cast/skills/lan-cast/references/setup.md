# Setup: catt in its own venv

`scripts/castctl.py ensure` does all of this. This page explains what it does, for when it fails.

[catt](https://github.com/skorokithakis/catt) ("Cast All The Things") is a Python CLI that
drives Google Cast devices. It is the only external tool these skills use, and it is kept in a
throwaway venv so nothing system-wide changes:

```bash
python3 -m venv ~/.cache/lan-cast/venv
~/.cache/lan-cast/venv/bin/pip install catt
~/.cache/lan-cast/venv/bin/catt --help
```

`ensure` looks for `catt` in this order:

1. `catt` on `PATH`, if the user already has it.
2. `$CAST_VENV/bin/catt`. `CAST_VENV` defaults to `${XDG_CACHE_HOME:-~/.cache}/lan-cast/venv`.
3. Neither found: it creates that venv and pip-installs `catt` into it.

If the install fails:

- **`ensurepip is not available` / `No module named venv`**: the distro ships venv separately
  (`python3-venv` on Debian/Ubuntu). Ask the user to install it. Don't install it yourself.
- **No network**: pip needs PyPI once. Run `ensure` again later.
- To start over, delete the venv folder and run `ensure` again.
