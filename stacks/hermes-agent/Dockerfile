FROM nousresearch/hermes-agent:v0.23.6

USER root

ENV OPENCODE_DISABLE_AUTOUPDATE=true

RUN curl -fsSL https://opencode.ai/install | bash -s -- --no-modify-path \
    && install -m 755 /root/.opencode/bin/opencode /usr/local/bin/opencode \
    && rm -rf /root/.opencode \
    && opencode --version

# Workaround for NousResearch/hermes-agent: Together's /v1/models returns a
# bare JSON array, but probe_api_models assumes {"data": [...]} and crashes
# (silently swallowed by the picker), so the model picker never populates the
# live catalog. The patch fails the build loudly if upstream changes.
COPY patches/fix-together-models-probe.py /tmp/fix-together-models-probe.py
RUN python3 /tmp/fix-together-models-probe.py /opt/hermes/hermes_cli/models.py \
    && rm /tmp/fix-together-models-probe.py
