# Installing with git

This is optional. Most people should use the [normal installation](INSTALL.md).

You can also run My Sky directly from a folder. It is the same program, and this is
the easier way if you want to change the code.

```bash
sudo apt install git python3-flask python3-requests
```

```bash
git clone https://github.com/darshan64-bit/my-sky.git ~/my-sky
```

```bash
cd ~/my-sky && python3 setup.py
```

To update:

```bash
cd ~/my-sky && git pull && python3 setup.py
```

To stop it and remove the services:

```bash
sudo systemctl disable --now my-sky-web my-sky-collector
```

```bash
sudo rm /etc/systemd/system/my-sky-web.service /etc/systemd/system/my-sky-collector.service
```

Your settings and history are in `~/my-sky/data`. Delete the `my-sky` folder if you
no longer need them.

## Changing from git to the package

1. Stop the git version with the two commands above.
2. Install the package, without starting the setup yet:

```bash
wget -q --show-progress --connect-timeout=10 -O /tmp/my-sky.deb https://github.com/darshan64-bit/my-sky/releases/latest/download/my-sky.deb && wget -q --connect-timeout=10 -O /tmp/my-sky.deb.sha256 https://github.com/darshan64-bit/my-sky/releases/latest/download/my-sky.deb.sha256 && (cd /tmp && sha256sum -c my-sky.deb.sha256) && sudo apt-get update -q && sudo apt install -y --no-install-recommends /tmp/my-sky.deb
```

3. Copy your settings and history:

```bash
sudo cp -r ~/my-sky/data/. /var/lib/my-sky/ && sudo chown -R my-sky: /var/lib/my-sky
```

4. Run the setup. Your old answers are already filled in:

```bash
sudo my-sky-setup
```
