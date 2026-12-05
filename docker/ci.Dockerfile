# Build/test container (Python 3.12 + the Qt runtime libraries) so a stock
# host needs only make + Docker, no sudo.
FROM python:3.12-bookworm
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
      libgl1 libegl1 libxkbcommon0 libxkbcommon-x11-0 libfontconfig1 libdbus-1-3 libglib2.0-0 binutils \
 && rm -rf /var/lib/apt/lists/* && pip install --no-cache-dir uv
