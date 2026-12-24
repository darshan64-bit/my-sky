# Security

## Reporting a security problem

Please do not write about a security problem in a public issue. Others could
use it before it is fixed.

Use the private form instead:
[report a security problem](https://github.com/darshan64-bit/my-sky/security/advisories/new).
You need a GitHub account, and only you and I can see the report.

Please tell me:

- what the problem is and what someone could do with it
- the steps to see it
- your Raspberry Pi model and Raspberry Pi OS version

Please do not include your keys, your exact location or your data folder.

This is a hobby project that I look after in my free time. I will read every
report and reply as soon as I can, but I cannot promise a date.

For anything else, please [open an issue](https://github.com/darshan64-bit/my-sky/issues).

## Which version gets fixes

Only the newest version. To update:

```bash
sudo my-sky-update
```

With git:

```bash
cd ~/my-sky && git pull && python3 setup.py
```

## What to know before you use it

My Sky is made for your own local network. Looking needs no login. Changing something on
the Settings page needs your settings code.

- **Who can open it.** Only the Pi itself, unless you answered `y` to "Open from
  phones and computers at home?" during setup. After that, every device on your network
  can open it without a password.
- **No encryption.** The website uses plain `http`, like many devices at home. The settings
  code is sent the same way, so please do not use it for anything else.
- **Map and weather keys.** Anyone who can open the website can read them. Please
  use free keys with no payment method attached.
- **Your location.** The map shows your station exactly where you entered it, to everyone
  who can open the website. If you do not want that, run `sudo my-sky-setup location` and
  enter a place nearby. The folder `/var/lib/my-sky` (with git, `~/my-sky/data`) holds your
  location, your keys and your settings code, so please do not share it.

Please also keep Raspberry Pi OS up to date. Flask and the other system packages
get their security fixes from there:

```bash
sudo apt update && sudo apt full-upgrade
```
