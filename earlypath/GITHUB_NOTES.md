# GitHub Export Notes

This export is intended to be a publishable code snapshot of `EarlyPath`.

Included:
- Root `README.md`
- Core `pipeline/` scripts
- `Model_v2/` experimental backend scripts
- `data/README.md`
- `models/README.md`
- `requirements.txt`
- `.gitignore`

Intentionally excluded:
- Raw dataset files
- Generated `.pkl` artifacts
- Saved model binaries
- Generated frontend payloads and HTML outputs

Why these were excluded:
- Large file size
- Cleaner public repo structure
- Avoid publishing dataset-derived artifacts or generated patient-level payloads

Recommended upload strategy:
1. Publish this export as the initial GitHub repo.
2. Add screenshots, a demo video link, and architecture notes.
3. Refactor later on a separate branch after the public snapshot is safely published.
