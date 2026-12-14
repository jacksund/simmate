FROM docker.io/library/ubuntu:22.04

# Avoid interactive prompts during package installation
ENV DEBIAN_FRONTEND=noninteractive
WORKDIR /root/

# =============================================================================
# Environment Variables
# =============================================================================

ENV OMP_NUM_THREADS=1 \
    PATH=/root/simmate/.venv/bin:/root/.local/bin:$PATH \
    VIRTUAL_ENV=/root/simmate/.venv \
    UV_WORKING_DIR=/root/simmate \
    DJANGO_SETTINGS_MODULE="simmate.config.django.settings" \
    SIMMATE_CONFIG_DIR=/root/simmate-config \
    DEBUG=False

# =============================================================================
# OS Dependencies
# =============================================================================

RUN apt-get update && \
    apt-get install -y --no-install-recommends \
        ca-certificates \
        curl \
        gcc \
        gfortran \
        git \
        libfftw3-dev \
        libopenblas-dev \
        libopenmpi-dev \
        m4 \
        make \
        wget \
        libxrender1 \
        libxext6 \
        libsm6 \
        libexpat1 \
        libfontconfig1 \
        libglib2.0-0 \
        gnupg \
        lsb-release && \
    apt-get clean && \
    rm -rf /var/lib/apt/lists/*

# =============================================================================
# PostgreSQL Client (for database backups via pg_dump)
# =============================================================================

# Client version must be >= the server's (see postgres image in the helm chart)
RUN curl -fsSL https://www.postgresql.org/media/keys/ACCC4CF8.asc | gpg --dearmor -o /usr/share/keyrings/postgresql-keyring.gpg && \
    echo "deb [signed-by=/usr/share/keyrings/postgresql-keyring.gpg] https://apt.postgresql.org/pub/repos/apt $(lsb_release -cs)-pgdg main" > /etc/apt/sources.list.d/pgdg.list && \
    apt-get update && \
    apt-get install -y --no-install-recommends postgresql-client-17 && \
    apt-get clean && \
    rm -rf /var/lib/apt/lists/*

# =============================================================================
# Quantum Espresso (Compilation & Installation)
# =============================================================================

# Downloads are pulled from Simmate's CDN. All steps are in a single RUN
# statement to avoid persisting transient source/tar files in intermediate layers.
RUN wget https://assets.simmate.org/qe-7.2-ReleasePack.tar.gz -O qe-7.2.tar.gz && \
    tar -xzf qe-7.2.tar.gz && \
    rm qe-7.2.tar.gz && \
    cd qe-7.2 && \
    ./configure && \
    make pw && \
    make install && \
    cd .. && \
    rm -rf qe-7.2

# =============================================================================
# Python (via uv)
# =============================================================================

# Install uv — adds to ~/.local/bin, which is already on PATH
RUN curl -Ls https://astral.sh/uv/install.sh | sh

# =============================================================================
# Simmate
# =============================================================================

# Copy source and install Python dependencies. Extras are only added for apps
# whose scheduled tasks run on workers (e.g. price_catalog pulls Yahoo prices)
COPY . simmate
RUN uv sync --extra price_catalog

# Download and setup SSSP pseudopotentials
RUN simmate-qe setup sssp

# =============================================================================
# Worker Setup
# =============================================================================

# Sets up a directory for worker execution so we don't clutter /root
RUN mkdir /simmate_workers
WORKDIR /simmate_workers

CMD ["simmate", "compute", "worker", "start"]
