"""Compatibility entry point with untranslated-output diagnostics enabled."""

if __package__:
    from .main import cli
else:
    from main import cli


if __name__ == "__main__":
    raise SystemExit(cli(dev=True))
