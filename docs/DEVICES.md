# Supported computers

My Sky needs Raspberry Pi OS or Debian, version 12 (Bookworm) or newer. On other 64-bit Linux systems, use
[Docker](DOCKER.md).

## PCs and other small computers

| Computer | Does it fit? | Good to know |
|---|---|---|
| **PC, laptop or server with Debian 12 or 13** | 🟢 Should work, with plenty of room | Each new version is installed and started on both, on GitHub's computers |
| **Other small computers and TV boxes** | 🟡 Should work with Debian 12 or newer, or Armbian based on it | Not with Android. A weak USB port may need a powered hub for the receiver |
| **Windows or Mac** | ❌ My Sky cannot be installed there | The website opens in any browser. Docker on Windows or a Mac is not tested |

## Raspberry Pi

| Model | Memory | Processor | Does it fit? | Good to know |
|---|---|---|---|---|
| **Pi 3A+** | 512 MB | 4 cores, 1.4 GHz | ✅ **Tested**, in use every day | One USB port, no network socket (Wi-Fi only) |
| **Pi 5** | 1 to 16 GB | 4 cores, 2.4 GHz | 🟢 Should work, with plenty of room | Use its own 27 W power supply |
| **Pi 500, 500+** | 8 or 16 GB | 4 cores, 2.4 GHz | 🟢 Should work, with plenty of room | A Pi 5 in a keyboard |
| **Pi 4B** | 1 to 8 GB | 4 cores, 1.5 or 1.8 GHz | 🟢 Should work, with plenty of room | A good choice with several feeders |
| **Pi 400** | 4 GB | 4 cores, 1.8 GHz | 🟢 Should work, with plenty of room | A Pi 4 in a keyboard |
| **Pi 3B, 3B+** | 1 GB | 4 cores, 1.2 or 1.4 GHz | 🟢 Should work well | |
| **Pi 2B** | 1 GB | 4 cores, 0.9 GHz | 🟡 Should work, but slower | No Wi-Fi: use a network cable |
| **Pi Zero 2 W** | 512 MB | 4 cores, 1 GHz | 🟡 Should work, but slower | The receiver needs a micro USB adapter (OTG) |
| **Pi Zero, Zero W, Pi 1** | 256 or 512 MB | 1 core, 0.7 or 1 GHz | 🔴 Not recommended | Too slow for a decoder and a website together |
| **Pi Pico** | under 1 MB | | ❌ Does not work | It cannot run Raspberry Pi OS |

✅ tested by me · 🟢 🟡 not used by me yet, judged by memory and speed

- **Memory:** keep about 100 MB free for My Sky. `free -m` shows it under "available". With
  several feeders on a computer with 512 MB it still runs, but pages can open more slowly.
- **System:** I use the 64-bit version of Raspberry Pi OS Bookworm. There is a package for 32-bit too. GitHub
  tests that one with the processor of the first Pi, only simulated. I have not used it on a real one. The Lite version, without a desktop, is best for 512 MB.
- **Phones and computers** only need a browser. They draw the map and the 3D view, not the computer that runs My Sky.

If it runs on yours, please [tell me](https://github.com/darshan64-bit/my-sky/issues), and I will update the table.

Next: the [installation guide](INSTALL.md).
