# The sandbox: every agent works in a container of this image, and the program uses it to recalculate workbooks, to
# turn presentations into PDF and to rerun the code behind a computed fact. Containers get no network beyond what a
# role allows.
# Build: docker build -t datasyn-sandbox:0.5 docker/sandbox
FROM python:3.12-slim
# LibreOffice, headless: recalculates the formulas of a workbook (an agent checking its own workbook and stage 5
# reading formula results both rely on it) and converts a pptx deliverable to PDF so that it can be read.
RUN apt-get update && apt-get install -y --no-install-recommends libreoffice-calc-nogui libreoffice-writer-nogui \
    libreoffice-impress-nogui && rm -rf /var/lib/apt/lists/*
# What an analyst's scripts need: reading filings (HTML, PDF), writing Excel, Word, PowerPoint and charts.
RUN pip install --no-cache-dir pandas==2.2.3 numpy==2.1.3 openpyxl==3.1.5 pypdf==5.1.0 cryptography==50.0.2 \
    beautifulsoup4==4.12.3 lxml==5.3.0 python-docx==1.1.2 python-pptx==1.0.2 XlsxWriter==3.2.0 matplotlib==3.9.2
# Codex, the agent harness GraphForge used, at a fixed version, so that nothing is installed while a task runs.
# Claude Code and Gemini CLI are added on top of this image when a role uses them (src/datasyn/agents.py).
RUN apt-get update && apt-get install -y --no-install-recommends nodejs npm ripgrep curl git ca-certificates \
    && rm -rf /var/lib/apt/lists/* && npm install -g @openai/codex@0.169.0 && npm cache clean --force
# LibreOffice needs a profile folder it can write to, and the container's user has no home: a wrapper points it at /tmp.
RUN printf '#!/bin/sh\nexec /usr/bin/soffice -env:UserInstallation=file:///tmp/libreoffice_profile "$@"\n' \
    > /usr/local/bin/soffice && chmod +x /usr/local/bin/soffice
RUN useradd -m worker
USER worker
WORKDIR /workspace
