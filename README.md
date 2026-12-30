# Middleware Deploy Validator

A local-first, **read-only** pre/post deployment validation tool for middleware administrators and DevOps engineers.

Capture the baseline for a change, perform the deployment outside this tool, then verify the same targets and export evidence. No runtime Python dependencies or external frontend libraries.

## Quick start

Python 3.10+ and a modern browser are required.

```bash
git clone https://github.com/nageshwarareddym-ux/middleware-deploy-validator.git
cd middleware-deploy-validator
python -m deployvalidator serve
```

Visit [http://127.0.0.1:8771](http://127.0.0.1:8771). On Windows, use `py -m deployvalidator serve` if needed.

Choose **Load sample deployment** for an explicitly synthetic example with four JBoss-style nodes, one failed post-check, comparison charts and exportable reports. This demo makes no network requests to the sample targets. To run real checks, select **New change**, supply a unique change ID, application, environment and authorized read-only HTTP(S) health endpoints, then capture the pre-check. Perform the deployment externally before running the post-check.

## Features

- Immutable baseline per change ID with append-only, repeatable post-check attempts.
- HTTP response status, duration through headers, absolute latency limit, and pre/post latency regression limit.
- Optional standalone JBoss EAP / WildFly management adapter using only fixed read-attribute GET requests: server state, JVM heap utilization, deployment status, and configured datasource enabled flags.
- Optional SHA-256 verification for a locally selected deployment artifact. The expected hash must be provided from a trusted source. Browser computes locally; no artifact file is uploaded.
- Clear pass/fail comparisons, latency charts, node and check-level evidence, synthetic demo, HTML/CSV/JSON exports.
- CLI commands with machine-readable output and exit codes for Jenkins and other CI systems.
- Local SQLite persistence and browser dashboard on IPv4 loopback.

## CLI workflow

Copy [examples/profile.json](examples/profile.json) to a private working profile and configure your own approved endpoints. The URLs in examples are illustrative and may not exist.

```bash
# 1. Capture baseline
python -m deployvalidator pre --change CHG-12345 --config profile.json

# 2. Perform the deployment using your existing process

# 3. Run post-check using the saved profile
python -m deployvalidator post --change CHG-12345

# 4. Export a report (latest post attempt or baseline if none)
python -m deployvalidator report --change CHG-12345 --format html --output report.html
python -m deployvalidator report --change CHG-12345 --format csv --output report.csv
python -m deployvalidator report --change CHG-12345 --format json --output report.json
```

Both stages print JSON and exit 0 when validation passes, 1 on a failed validation, or 2 on a configuration/operational error. A successful `report` command exits 0 even when the report records a failed validation; **use the pre/post command exit status to gate deployment**. Keep the same `--data-dir` for all steps. `report --attempt NUMBER` selects a specific one of the 50 most recent attempts. A change with a failed baseline never receives a passing comparison; investigate, then start a new change ID. Re-run post to append a new attempt while preserving the baseline and previously recorded attempts.

The dashboard and CLI use the same default `validator-data/validator.sqlite3` under the current directory. Use `--data-dir /path/to/private-directory` to isolate environments. Optional installation: `python -m pip install .`, then use `deployvalidator` instead of `python -m deployvalidator`.

### Jenkins example

[examples/Jenkinsfile](examples/Jenkinsfile) is a pipeline skeleton. Replace the deployment stage with your approved deployment procedure, connect your approved Jenkins credentials, and ensure the workspace survives the pre/post stages. Do not commit real profiles or export sensitive evidence to public build logs/artifacts. The sample deliberately does not deploy anything.

## Profile fields

| Field | Purpose |
| --- | --- |
| name, environment | Display labels |
| targets | 1–12 uniquely named targets |
| target.url | Authorized HTTP(S) health URL; no URL credentials, query or fragments |
| timeout | Network socket timeout, 1–15 seconds (default 5) |
| expected_min / expected_max | Allowed HTTP status range (default 200–299) |
| max_latency_ms | Absolute duration limit, default 2000 ms |
| max_regression_ms | Maximum allowed post minus pre duration, default 500 ms; 0 disables this check |
| management | Optional JBoss/WildFly object |
| artifact_sha256 | Optional expected SHA-256 (64 hex characters) |

See [examples/jboss-profile.json](examples/jboss-profile.json) for management configuration. The application checks HTTP plus management attributes if configured. Failed mandatory baseline or post checks fail the result. Pre-deployment checks for a deployment that need not exist are explicitly skipped; the post check requires OK. A latency regression only compares successful HTTP checks.

### JBoss / WildFly management adapter

The optional adapter assumes a **standalone** management endpoint, with supported attributes exposed and permitted by the server's version/configuration. It never submits deployment or write operations. It reads:

- root `server-state`, requiring `running`;
- `core-service=platform-mbean/type=memory` heap-memory-usage, requiring a positive known maximum and configured utilization threshold;
- `deployment=<name>` status, requiring `OK` after deployment, optionally before;
- configured non-XA `subsystem=datasources/data-source=<name>` enabled flags, requiring true. This confirms configuration state, **not database connectivity or pool health**.

Resource names can contain letters, digits, dots, underscores and hyphens. Server versions and authentication mechanisms differ; the adapter is currently tested against a simulated management server, **not a real JBoss or WildFly installation**. Basic and supported Digest authentication challenges use Python's standard library. If a read fails or a value cannot be verified, the check fails rather than silently passing.

Credentials are read only from environment variables, not entered or persisted in the dashboard/profile. For a target with credential prefix `JBOSS_NODE1`, configure these three variables in your approved secret-management mechanism (e.g., Jenkins credential bindings):

- `JBOSS_NODE1_USER`
- `JBOSS_NODE1_PASSWORD`
- `JBOSS_NODE1_URL` — exact approved management URL, e.g. `https://localhost:9993/management`.

The URL binding is checked before credentials can be used. Credentialed non-loopback management endpoints require HTTPS (only literal 127.0.0.1 or ::1 may use HTTP). Use a least-privilege read-only account; never expose or commit credentials. For internal CA certificates, supply `--ca-file /path/to/approved-ca.pem` to pre, post or serve; TLS verification and hostname checks remain enabled. The tool does not use an HTTP proxy or follow redirects.

Documentation consulted: [Red Hat JBoss EAP management HTTP API](https://docs.redhat.com/en/documentation/red_hat_jboss_enterprise_application_platform/7.4/html/configuration_guide/jboss_eap_management), [WildFly Admin Guide](https://docs.wildfly.org/30/Admin_Guide.html).

### Artifact verification

Set `artifact_sha256` to the approved expected hash in the profile. Supply the local file on **both** stages with `--artifact /path/to/application.war`. The CLI hashes the file in chunks. The browser can hash files up to 128 MiB with Web Crypto. The tool checks the selected local file only, not the bytes deployed on a remote server. A missing hash or mismatch fails the stage when an expected hash is configured.

## Safety, limits and evidence

Only authorized, non-mutating endpoints may be configured. HTTP checks do not inspect response bodies and never follow redirects. Management reads retain selected values and generic errors, not raw responses or secrets. State, URLs, names and reports still contain confidential infrastructure data; use appropriate OS permissions and keep the database private. Browser and CLI are single-user local tools, not multi-tenant services. Do not proxy the dashboard or expose it remotely. Do not run against actual company infrastructure without organizational approval.

Checks run across at most four targets at a time. DNS and socket activity can exceed the configured timeout; it is not a hard total deadline. The dashboard lists the 200 latest changes and 50 latest post attempts per change. Earlier records remain in SQLite; there is no automatic retention/deletion or encrypted-at-rest storage. Stop the process before manually backing up or removing the database. SQLite is not an immutable compliance log against an actor with filesystem access.

No deployments, server restarts, datasource connection tests, remote commands, automatic rollback, remote disk-space checks, log scans, domain-mode management, or XA/pool utilization checks are performed in this version. Endpoint-level Spring Boot and Tomcat checks work when their authorized health endpoints report appropriate HTTP status; internal metrics are not parsed. A passing report only demonstrates the configured checks at the capture times.

## Development

```bash
python -m unittest discover -s tests -v
```

Tests use local mock HTTP/management servers and synthetic artifacts only. For the optional browser test:

```bash
python -m pip install playwright
python -m playwright install chromium
python -m tests.browser_check
```

See [CONTRIBUTING.md](CONTRIBUTING.md), [SECURITY.md](SECURITY.md), and [CHANGELOG.md](CHANGELOG.md).

## Roadmap

- Validate against actual JBoss EAP/WildFly installations, add domain-mode and version-aware adapters.
- Approved remote host diagnostics, datasource connectivity and runtime pool metrics.
- Integration with LogSift Local for sanitized new-error comparisons, Spring Boot health components, and richer change-ticket evidence.
- Optional CI integrations and notifications.

[MIT License](LICENSE). Independent project; not affiliated with middleware vendors.
