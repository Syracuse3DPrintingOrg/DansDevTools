# Security

## Reporting

Use Report a Vulnerability on the repository's Security page on GitHub. Please do not open a public issue for it. This is a hobby project, so an answer can take a while.

## What to expect

- The console can change every device it knows, with administrator rights. Its password and `/var/lib/ddt-console` deserve the care you give a root password.
- The console and the tools speak plain HTTP and are made for a network you trust. Do not expose them to the internet.
- The tools' own pages have no password. They only read until writes are allowed for them on that device.
- A module from somebody else is a program you install as an administrator, and its page shares the console's address. Add only what you trust.
