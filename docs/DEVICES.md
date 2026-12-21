# Supported Raspberry Pi models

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

✅ tested by me · 🟢 🟡 not tested yet, judged by memory and speed

- **Memory:** keep about 100 MB free for My Sky. `free -m` shows it under "available". With
  several feeders on a 512 MB Pi it still runs, but pages can open more slowly.
- **System:** I use the 64-bit version of Raspberry Pi OS Bookworm. The package is the same
  for 32-bit, which I have not tested. The Lite version, without a desktop, is best for 512 MB.
- **Phones and computers** only need a browser. They draw the map and the 3D view, not the Pi.

Does it run on yours? Please
[tell me](https://github.com/darshan64-bit/my-sky/issues), and I will update the table.

Ready? Go to the [installation guide](INSTALL.md).
