FROM docker.io/library/node:24-bookworm-slim

# The official Node base still bundles vulnerable tar 7 in npm. Keep the npm
# CLI and the application lockfile while replacing only that bundled module.
COPY npm/package.json npm/package-lock.json npm/patch-pacote.cjs /opt/commerce-npm-security/
RUN npm ci --prefix /opt/commerce-npm-security --ignore-scripts --no-audit --no-fund \
    && bundled="$(npm root -g)/npm/node_modules/tar" \
    && test -f "$bundled/package.json" \
    && rm -rf "$bundled" \
    && ln -s /opt/commerce-npm-security/node_modules/tar "$bundled" \
    && node /opt/commerce-npm-security/patch-pacote.cjs "$(npm root -g)" \
    && npm --version
