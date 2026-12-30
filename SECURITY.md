# Security

This is a read-only, single-user, loopback-bound local tool. Do not expose it through a public network or reverse proxy. Only check explicitly authorized, non-mutating endpoints using least-privilege access. Management operations are fixed read-attribute GET requests; no arbitrary commands are accepted. Credential environment variables are bound to the approved management URL; use HTTPS for remote management and trusted CAs. Never commit credentials, corporate profiles, internal endpoints, deployment artifacts or stored reports.

Local dashboard API safeguards are not full authentication, and local SQLite is not tamper-resistant or encrypted. Protect its directory through OS access controls.

For vulnerabilities, use private GitHub vulnerability reporting if available, or contact a maintainer privately. Share only synthetic reproduction details and affected versions; avoid public exploit information or sensitive company metadata.
