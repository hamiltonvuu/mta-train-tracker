# Subway arrival sign

Powers a 128x64 LED board that shows upcoming New York subway trains:

- top half: N and W trains to Manhattan from Queensboro Plaza
- bottom half: all trains from Queens Plaza
- side column: time, date and weather (128x64 only)

Arrivals come from a train server (for example `../rust`), which reads the MTA feeds.
This folder asks it for arrivals and draws them. The weather comes from Open-Meteo.

## Hardware

- Raspberry Pi 4 (64-bit OS)
- Adafruit RGB Matrix Bonnet
- four 32x64 panels on one chain, two wide by two high
- a separate 5V supply for the panels

## Run with the emulator (no panels)

```sh
uv sync
uv run python sign.py --size 128x64 --server http://<server>:8902 --no-debug
```

Then open `http://<pi>:8890`.

## Server token

If the server has `API_TOKEN` set, set the same value here before starting the sign:

```sh
export API_TOKEN=<token>
```

With `sudo`, use `sudo --preserve-env=API_TOKEN`, or the token is dropped.

## Run on the panels

Once, turn off onboard audio, which conflicts with the panel timing, and reboot:

```sh
sudo sed -i 's/^dtparam=audio=on/dtparam=audio=off/' /boot/firmware/config.txt
echo "blacklist snd_bcm2835" | sudo tee /etc/modprobe.d/blacklist-rgb-matrix.conf
sudo update-initramfs -u
sudo reboot
```

Install the panel library and run:

The library's build needs Pillow's C headers, which the installed Pillow doesn't include.
Take them from the source of the version in `uv.lock`:

```sh
url=$(grep -oE 'https://[^"]*/pillow-[0-9.]+\.tar\.gz' uv.lock | head -1)
mkdir -p ~/pillow-headers && curl -fsSL "$url" | tar -xz -C ~/pillow-headers --strip-components=1
CFLAGS="-I$HOME/pillow-headers/src/libImaging" uv sync --extra panel
sudo --preserve-env=API_TOKEN .venv/bin/python sign.py --size 128x64 --server http://<server>:8902 \
  --rows 32 --cols 64 --chain 4 --mapper "Remap:128,64|0,0s|64,0s|64,32n|0,32n" --slowdown 4
```

`Remap` lists the panels in cable order from the Bonnet. Each entry is that panel's top-left
corner in the picture, then `n` for upright or `s` for upside down. Seen from the front, this
sign's cable starts top left, goes right, then down and back left, and the top two panels are
mounted upside down.

For the other common wiring, where the second row is upside down, use `--mapper U-mapper`.

While the library is installed the emulator is not used. `uv sync` (without `--extra panel`)
removes it again.

The sign shows trains due in the next 30 minutes; change that with `--minutes` (1 to 180).

## Keeping it up to date

The code here is copied from `../python`. Changes made there don't reach this folder on their own.
