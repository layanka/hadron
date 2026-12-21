# Hadron
The goal is to build a robot with more and more capabilities.


At this point (March 2025), the robot:
  - Is programmed with Python
  - Can be controlled through a web page (FastAPI server) which allows to control it via a touch joystick on your phone, the arrow keys of your keyboard or a bluetooth game controller.
  - Streams live video on the web page

#### For hardware, it is based on:

Raspberry Pi 5 (wil work with other versions) : https://www.raspberrypi.com/products/raspberry-pi-5/
  - I think that other versions would work better for portable solution
    
(still unused so far) Raspberry Pi AI Kit (will work with the Raspberry Pi AI HAT+) : https://www.raspberrypi.com/products/ai-kit/
  - I plan to leverage this but a lot (most) of AI solutions can still be implemented without a dedicated AI module.
    
Raspberry Pi Camera Module 3 : https://www.raspberrypi.com/products/camera-module-3/
  - Other cameras can be used, code might need tweeking

Adafruit crickit HAT: https://www.adafruit.com/product/3957
  - The Motor Hat might be sufficient if you don't use the other capabilities of the Crickit

For mobility:
- Mini Robot Rover Chassis Kit (you'll need extra spacers if you have the AI Kit as well)
- A simple 4xAA holder (similar to https://www.adafruit.com/product/830) to power the Crickit
- A power bank to power the Raspberry Pi. hard to find a good one for the Pi 5. This one works: https://www.amazon.ca/-/fr/dp/B0DD3JZ1QR?ref=ppx_yo2ov_dt_b_fed_asin_title&th=1. Look for something small, with at least one output of 25W+. The Pi 5 needs 5V and 3A, I have not found any that fits the bill perfectly, aside from dedicated solutions in the type a UPS with extension circuit board which might be what you're looking for if you're looking for a robust solution.

Note that nothing fits perfectly here: Staking 3 boards requires extra parts (pin extensions, etc.), the Rover Kit was not meant for the Pi 5 originally and not for 3 boards, you will need to strip some wires, etc.



## Getting Started

Tested on a Raspberry Pi 5 with Raspberry Pi OS Lite (64-bit), based on Debian 13. Enable I2C for the
Crickit, then install the system packages:

```bash
sudo raspi-config nonint do_i2c 0
sudo apt install -y --no-install-recommends git i2c-tools joystick rpicam-apps-lite \
  python3-libcamera python3-picamera2 python3-dev build-essential swig liblgpio-dev
sudo reboot
```

The camera modules come from these packages: `rpi-libcamera`, from PyPI, no longer builds against the
`libcamera` of Debian 13. `swig` and `liblgpio-dev` are there to build `lgpio`.

Check the hardware, with the Crickit powered on:

```bash
i2cdetect -y 1                 # the Crickit answers at address 49
rpicam-hello --list-cameras    # the camera is listed
```

Install [uv](https://docs.astral.sh/uv/getting-started/installation/), log in again so that it is
found, then:

```bash
git clone https://github.com/layanka/hadron.git ~/Code/hadron
cd ~/Code/hadron
uv venv --python /usr/bin/python3 --system-site-packages
uv sync --extra robot --no-dev
```

`--system-site-packages` lets the project see the camera modules of the system, which only exist for
its own Python: hence `/usr/bin/python3`.

Start the server, wheels off the ground the first time:

```bash
uv run --no-sync src/hadron/app.py
```

`--no-sync` keeps `uv` from syncing again without `--extra robot`, which would remove the hardware
packages. To start the server at boot instead, see
[Start the server with the Raspberry Pi](#start-the-server-with-the-raspberry-pi).

## Development

The project uses the Python version in `.python-version` (3.13), the one Debian 13 provides. It is not
the latest stable one: the `python3-libcamera` package is built for that version only, and the robot
cannot use another. Move to a newer Python once the system of the Raspberry Pi provides this package
for it; `find /usr/lib/python3 -name "_libcamera*.so"` shows the version it is built for.

No Raspberry Pi is needed to work on the code: the tests replace the hardware with fakes.

```bash
brew bundle              # once: prek, gitleaks, actionlint, shellcheck
prek install             # once per clone: commit and push hooks
prek run --all-files     # every hook, by hand

uv run pytest -q --cov   # tests and coverage
uv run ruff check .      # lint
uv run ruff format .     # formatting
uv run ty check          # typing
```

CI runs the same checks on every pull request, plus a search for secrets in the whole history.
Claude also reviews each pull request opened from a branch of this repository (`relecture.yml`). It
only comments, and it signs in to the Claude API without a stored key (workload identity federation).
`main` only receives pull requests: the hooks refuse direct commits and pushes.
Dependabot opens one pull request a week for Python and one for GitHub Actions. The `versions.yml`
workflow opens an issue for the pinned versions Dependabot does not follow (uv, gitleaks).

`src/hadron/mcp` is excluded from lint and typing: it targets an API that `fastmcp` does not provide
and does not start. It needs a rewrite.

## Miscellaneous

### Start the server with the Raspberry Pi

`systemd/hadron.service` starts the server at boot, and again if it crashes. It expects the project in
`~/Code/hadron`, with its virtual environment in `.venv`. On the Raspberry Pi, in the project directory:

```bash
mkdir -p ~/.config/systemd/user
ln -s ~/Code/hadron/systemd/hadron.service ~/.config/systemd/user/
sudo loginctl enable-linger "$USER"   # start at boot, without waiting for a login
systemctl --user daemon-reload
systemctl --user enable --now hadron
```

Turn on the motor battery first, then the Raspberry Pi, then the game controller. If the Crickit has no
power when the server starts, the page and the video work but the robot does not move: turn it on, then
restart the server. The controller can be turned on, or come back, at any time.

```bash
systemctl --user status hadron     # is it running?
journalctl --user-unit hadron -f   # messages, live (lost when the Pi restarts)
systemctl --user restart hadron    # after a code update
systemctl --user stop hadron       # stops the motors too; do it before starting the server by hand
systemctl --user disable hadron    # no longer start at boot
```

Anyone on the same network can open the page and drive the robot.
