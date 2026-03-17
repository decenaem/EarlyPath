# Frontend Notes

This directory contains the portable HTML template used by `pipeline/05_build_html.py`.

`earlypath_legacy_template.html` is a legacy template from an early version of
the project and is retained only for build compatibility. The public-facing
output and branding are `EarlyPath`.

Generated files such as:
- `app_data.json`
- `earlypath.html`

are intentionally excluded from the public repo and are recreated by running
pipeline steps 4 and 5.
