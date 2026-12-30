# Contributing

Fork the repository and make changes on a branch. Run `python -m unittest discover -s tests -v`, add deterministic local tests, and describe behavior, limitations and validation results in your pull request. Document changes to profiles and reports.

Keep runtime dependencies minimal and management operations narrowly read-only. Do not disable TLS verification, add implicit scanning, follow redirects, or store raw management responses. Use only synthetic test data. Never commit internal infrastructure details, credentials, private artifacts or reports.
