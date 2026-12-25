# The official 7-Zip: Debian's own build cannot read rar. A new release means a new version and new checksums here.
FROM python:3.12-slim AS sevenzip
ARG TARGETARCH
ADD --checksum=sha256:2b539cf067b2ad48e1baa5093dbaa8818b73542d1222a0ffde9dc5f2922ea62e \
    https://github.com/ip7z/7zip/releases/download/26.06/7z2606-linux-x64.tar.xz /amd64.tar.xz
ADD --checksum=sha256:edcc408aacce77da5223728f2eceb5e9f6dc713b8a9df934ad21e2a7f7560627 \
    https://github.com/ip7z/7zip/releases/download/26.06/7z2606-linux-arm64.tar.xz /arm64.tar.xz
RUN python -m tarfile -e "/$TARGETARCH.tar.xz" /7zip

FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends \
    libreoffice-writer libreoffice-impress poppler-utils fonts-noto-cjk fonts-liberation \
    && rm -rf /var/lib/apt/lists/* && mkdir /scratch && chown 65534:65534 /scratch
ENV PYTHONDONTWRITEBYTECODE=1
COPY --from=sevenzip /7zip/7zz /usr/local/bin/
COPY --from=sevenzip /7zip/License.txt /usr/share/doc/7zip/
COPY fonts.conf /etc/fonts/local.conf
COPY render.py /render.py
USER 65534:65534
CMD ["python", "/render.py"]
