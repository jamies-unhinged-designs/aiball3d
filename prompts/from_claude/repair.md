# Repair pass

**Author:** Claude.

Send this when a check fails. It keeps the fix small and keeps the script in charge.

```text
This AIBALL 3D check failed:
[PASTE THE FAILING LINES OF THE REPORT]

Fix only that. Use the source tags (scene_digest, source field) to find the function
in the build script that made the failing object. Change that function or its
constants, then rerun the build so it replaces only its own objects. Do not regenerate
the whole script and do not hand-edit geometry in the viewport.

Rerun the same checks plus any check the change could affect. Report each one
before and after, with measured values.
```
