# Security policy

## Reporting a vulnerability

Please don't describe a vulnerability in a public issue. Open an issue that says
only that you have a security report, and a maintainer will arrange a private
channel. If this repository's **Security** tab shows **Report a vulnerability**,
use that instead.

Never send real vault files, salts, keys or passphrases.

## What GhostDrive protects

Vaults, files, projects, inventories and health data are encrypted with a key
derived from your passphrase and a salt stored on the drive. Someone who has the
drive but not the passphrase has to guess the passphrase.

It does not protect against:

- Malware on the computer you plug the drive into, or anyone using it while
  you're logged in.
- Weak passphrases. Anyone with the drive has the salt and can guess offline.
- Someone reading a deployed agent's folder. Each agent's `.key` file sits beside
  the config it decrypts, so that encryption only helps if the two are separated.
- A malicious update. The chat update protocols download and install code without
  checking a signature.

## Rules for contributors

- Save user data through `core/storage.py`. Writing with `open(path, "wb")` can
  destroy the existing file if the drive is unplugged.
- Never write decrypted user data to the drive.
- Use `secrets`, not `random`, for passwords, keys and tokens.
- Don't pass user or model text to a shell.
