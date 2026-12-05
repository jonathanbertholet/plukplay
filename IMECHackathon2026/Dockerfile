FROM ghcr.io/astral-sh/uv:0.10.5 AS uv
FROM python:3.12-slim-bookworm

COPY --from=uv /uv /usr/local/bin/uv

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        build-essential ca-certificates ffmpeg git libgl1 libglib2.0-0 libusb-1.0-0 v4l-utils \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
ENV UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never PYTHONUNBUFFERED=1

COPY pyproject.toml uv.lock ./
COPY scripts/defer_pymycobot_phoenix.py ./scripts/
RUN --mount=type=cache,target=/root/.cache/uv uv sync --locked --no-dev \
    && /app/.venv/bin/python scripts/defer_pymycobot_phoenix.py

COPY launch.py ./
COPY lelab/lelab ./lelab/lelab
COPY lelab/frontend/dist ./lelab/frontend/dist
COPY mecharm/lerobot_robot_mecharm ./mecharm/lerobot_robot_mecharm
COPY scripts/oakd_bridge.py ./scripts/oakd_bridge.py
COPY configs ./configs

EXPOSE 8000
CMD ["/app/.venv/bin/python", "launch.py", "--no-open"]
