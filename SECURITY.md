# Security

Protea is a local research service, not an internet-facing multi-tenant platform.
Bind it to loopback, protect both service and writer tokens, and restrict artifact
roots to directories the process is allowed to read. Run untrusted tools in a
separate sandbox; memory text must not be treated as system instructions.

Do not commit tokens, `.env` files, runtime archives, private protein structures or
provider traces. Use placeholder values in issue reports.

For a suspected vulnerability, use the hosting platform's private vulnerability
reporting feature if enabled, or contact the repository maintainer privately.
Do not open a public issue containing credentials or sensitive evidence. No fixed
response SLA or independent security certification is claimed.
