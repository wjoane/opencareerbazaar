# Security policy

OpenCareerBazaar stores resumes, so we take security and privacy problems seriously.

## Report a problem

**Do not open a public issue.** Use GitHub's private reporting instead: on the
repository page, open **Security**, then **Report a vulnerability**. Only the
maintainers can read the report.

Please include:

- what is affected, and the commit ID;
- the steps to reproduce it;
- what an attacker could do with it.

Use invented data only. Do not access other people's data, and test on your own
installation.

This is a volunteer project without guaranteed response times. We will confirm your
report, keep you informed, and credit you when the fix is published if you wish.

## Supported versions

There are no releases yet. Only the latest state of `master` receives security fixes.

## If you run your own installation

- Replace every default password and key from `.env-example`. They are public.
- Do not expose Postgres, Redis, MinIO, LiteLLM or MLflow to the internet.
- With the default settings, job ads and resume text are sent to external AI providers.
  See the note on data egress in the [README](README.md#system-overview).
