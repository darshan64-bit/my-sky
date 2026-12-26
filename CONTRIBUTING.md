# Contributing to My Sky

Thank you for helping. My Sky is a hobby project that I look after in my free time, so
small, clear contributions are the easiest to take in.

## Reporting a problem or an idea

[Open an issue](https://github.com/darshan64-bit/my-sky/issues). Please tell me:

- what you did, what you expected and what happened instead
- your Raspberry Pi model, Raspberry Pi OS version and decoder (Glint, readsb,
  PiAware, ultrafeeder or adsb.im)
- the My Sky version, shown at the bottom of the website

Please do not include your keys, your exact location or your data folder.

**Security problems** go through the private form instead, as described in
[SECURITY.md](SECURITY.md).

## Suggesting a change in the code

Pull requests are welcome for fixes and small improvements. For anything larger, please
open an issue first, so we can agree on the idea before you spend time on it.

A change can be taken in when:

- **It stays light.** My Sky must keep running well on a Raspberry Pi with 512 MB of
  memory. No new database server, no new heavy libraries, and nothing that writes to the
  SD card more often.
- **It is tested.** New features and fixes come with a test where one is possible: in
  `tests/install.py` for anything about installing, setting up or updating, and in
  `tests/fuzz_parsers.py` for code that reads data from outside.
- **The checks pass.** GitHub runs them on every change: the install tests, the Debian
  tests, CodeQL, Pyflakes and the fuzz tests.
- **It respects other services.** Use official APIs and published files only, keep their
  credits, and do not ask them more often than needed. See the [credits](docs/CREDITS.md).
- **It keeps privacy.** Nothing about the user leaves their Pi unless a feature needs it,
  and then only what it needs.

Write code and text in plain, simple English. Aircraft open on click, never on hover.

## Running it from source

The [git guide](docs/GIT.md) shows how to run My Sky directly from a folder. To try the
fuzz tests without extra tools:

```bash
python3 tests/fuzz_parsers.py --quick
```

## Licence

My Sky is under the [MIT licence](LICENSE). By sending a contribution, you agree that it
is shared under the same licence.
