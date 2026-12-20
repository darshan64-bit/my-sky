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

My Sky is made for your own local network. Please do not open it to the internet.

- **Who can open it.** Only the Pi itself, unless you answered `y` to "Open from
  other devices at home?" during setup. After that, every device on your network
  can open it without a password.
- **No encryption.** The website uses plain `http`. Please choose an admin key
  that you do not use anywhere else.
- **Map and weather keys.** Anyone who can open the website can read them. Please
  use free keys with no payment method attached.
- **Admin key.** Only a scrambled form (a hash) is stored. After five wrong tries
  in an hour, that address has to wait. The admin console shows information and
  cannot change anything.
- **Your location.** The website shows it rounded to about 1 km. The exact
  location is in `/var/lib/my-sky` (with git, `~/my-sky/data`), so please do not
  share that folder.
- **The file check.** My Sky stops if one of its files was changed. This protects
  against accidents and bad downloads. It does not protect against someone who
  already has access to your Pi.

Please also keep Raspberry Pi OS up to date. Flask and the other system packages
get their security fixes from there:

```bash
sudo apt update && sudo apt full-upgrade
```
