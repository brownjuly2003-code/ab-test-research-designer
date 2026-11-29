# Reserved — not shipped

Nothing in this directory is imported by the running application, and nothing
here ships in the wheel (`[tool.setuptools.packages.find] exclude` in
`pyproject.toml`; `scripts/check_wheel_payload.py` fails the build if a
`reserved/` member appears in a wheel namelist).

The remaining converter is kept, not deleted, because a future compatibility
path may need it:

| Module | Kept for |
|---|---|
| `legacy.py` | Converting a legacy project record into a frozen protocol, so the pre-Trialmark corpus can be replayed rather than retyped. |

It is covered by its test in `app/backend/tests/reserved/`, which stays in the
gate. A reserved module that stops compiling is a reserved module nobody can
revive, so the test is the point of keeping it here rather than in Git history.

If you are about to import something from here into `app/backend/app`, that is
the moment the module stops being reserved: move it back out, put it in the
wheel, and delete its row above.
