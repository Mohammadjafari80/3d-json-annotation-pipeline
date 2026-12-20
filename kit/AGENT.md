# Single-image workspace

Use the shared kit as read-only. Work only with the supplied image, ASTRA.md, these tools and the output directory assigned to this job. Keep your files separate from those of other agents.

1. Read ASTRA.md and inspect the supplied image. Use its displayed orientation and coordinate system. Save the compact JSON as JOB/answer.json.
2. Run the following command with the assigned paths. Use absolute paths if running outside the kit.

```sh
python -B preview.py JOB/answer.json --image IMAGE --out JOB/review --overlay --strict
```

3. Check JOB/review/projection.png and checks.json. Orange marks visible measurements. Cyan marks projected boxes. Inspect E–H for object identity, facing, clipping, contacts, occlusion and binding. Check the nearest and farthest objects. Verify visible text, salience and the shared scale. Low overlap may be legitimate for occluded or irregular shapes.
4. Correct actual errors in your answer and rerun. Never overwrite observations simply to match projections. Exit 1 indicates review flags, exit 2 indicates an error. Keep justified uncertainty in the notes.
5. JOB/review/scene.json is the expanded annotation. Return the requested output and mention any remaining limitations. If tools are unavailable, return only the compact JSON without claiming verification.

For expansion without rendering, use `python -B compact.py JOB/answer.json --image IMAGE --out JOB/scene.json`.