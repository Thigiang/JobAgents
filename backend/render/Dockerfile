# The sandbox that turns resumes into PDFs. Users' LaTeX and Word files are untrusted, so they are only ever
# compiled in here: no network, no access to the server's files, a non-root user, and tight limits on time,
# memory and processes (set by app/render.py when it starts the container).
#
# Build:  docker build -t jobagents-render:1 backend/render
FROM debian:bookworm-slim

ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends \
        # LaTeX: the packages resume templates commonly use (titlesec, enumitem, fontawesome5, moderncv...)
        texlive-latex-base texlive-latex-recommended texlive-latex-extra \
        texlive-fonts-recommended texlive-fonts-extra texlive-xetex lmodern \
        # Word: LibreOffice without a screen, plus fonts with the same sizes as Calibri, Cambria, Arial, Times
        libreoffice-writer-nogui fonts-crosextra-carlito fonts-crosextra-caladea fonts-liberation2 fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/* /usr/share/doc/* \
    && useradd --uid 1000 --create-home render

COPY render.sh /usr/local/bin/render
RUN chmod 755 /usr/local/bin/render
USER render
WORKDIR /work
ENTRYPOINT ["/usr/local/bin/render"]
