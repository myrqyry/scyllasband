import sys

from scyllasband.bootstrap import ensure_environment

if __name__ == "__main__":
    if len(sys.argv)>1 and sys.argv[1] in ("doctor","benchmark"):
        # Diagnostics must never install anything or relaunch a different interpreter.
        from scyllasband.diagnostics import main
        raise SystemExit(main(sys.argv[1:]))
    ensure_environment(sys.argv[1:])
    from scyllasband.cli import main

    raise SystemExit(main())
