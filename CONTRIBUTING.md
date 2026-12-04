# Contributing

Describe the concrete behavior you want to change and include a small synthetic CSV and schema that reproduce it. Avoid sharing production exports, client data or credentials.

Run `python3 -m unittest discover -s tests -v` and `python3 demo.py` before submitting a change. Add a behavior test for a new rule or a reproduced defect. Keep normalization explicit and deterministic, preserve source bytes and the distinction between record rejection and fatal file errors.

Retain attribution and licensing for any external material. Explain validation evidence and remaining limits in the pull request; do not infer performance from the small example fixtures.
