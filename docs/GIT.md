# Building My Sky yourself

This is optional. Most people should use the [normal installation](INSTALL.md): it is the same program, built by GitHub.

My Sky is one program, written in Rust. I never build it on my Raspberry Pi 3A+, because 512 MB of memory
is too little for that. Use a PC, or a Pi with more memory.

You need git, a C compiler, and [Rust](https://rustup.rs) 1.89 or newer. The Rust of Debian is too old.

```bash
sudo apt install git build-essential
```

```bash
git clone https://github.com/darshan64-bit/my-sky.git ~/my-sky
```

```bash
cd ~/my-sky && cargo build --release
```

To see it without installing anything, start it in this folder. The website is then at `http://localhost:5000`,
and everything it saves is in the folder `data`. Put your own location into the first command:

```bash
mkdir -p data && echo '{"latitude": 51.5074, "longitude": -0.1278, "home_network": false}' > data/settings.json
```

```bash
MY_SKY_DATA=$PWD/data target/release/my-sky
```

To install what you built, make a package of it. Then go on as in the [installation guide](INSTALL.md):

```bash
packaging/build.sh 99.0 target/release/my-sky $(dpkg --print-architecture) && sudo apt install ./dist/my-sky-$(dpkg --print-architecture).deb && sudo my-sky-setup
```

The number 99.0 is higher than every release, so `sudo my-sky-update` leaves it alone.

## Changing from git to the package

Until version 0.9.36, My Sky was written in Python and could also run from a folder. That is over. Your history and settings come with you:

1. Stop the old version:

```bash
sudo systemctl disable --now my-sky-web my-sky-collector && sudo rm /etc/systemd/system/my-sky-web.service /etc/systemd/system/my-sky-collector.service && sudo systemctl daemon-reload
```

2. Install the package with the command from [step 6 of the guide](INSTALL.md#step-6-install-my-sky). When it asks the
   first question, press Ctrl + C.

3. Copy your settings and history:

```bash
sudo cp -r ~/my-sky/data/. /var/lib/my-sky/ && sudo chown -R my-sky: /var/lib/my-sky
```

4. Run the setup. Your old answers are already filled in:

```bash
sudo my-sky-setup
```
