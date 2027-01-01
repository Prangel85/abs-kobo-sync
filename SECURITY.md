# Security

Only the latest release gets security fixes.

**Please do not open a public issue for a vulnerability.** Use *Report a vulnerability* in the
[Security tab](https://github.com/Prangel85/abs-kobo-sync/security) of this repository. If that button is missing, open
an issue that only asks for a private contact, without details.

This is a spare-time project with no guaranteed response time.

## What to know when running it

- The address written in the Kobo contains a secret key. It gives access to that reader's books and progress, not to the
  web page. *Unpair* cancels it.
- The `data` folder contains the API keys of Audiobookshelf and Komga, in clear text: the app needs them to work. Protect
  it and its backups.
- With `AUTH_PROXY_HEADER`, anyone who can reach the port directly can pretend to be any user. Do not publish the port,
  and set `AUTH_PROXY_TRUSTED_IPS`.
