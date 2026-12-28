railway_require_tools() {
    local missing=() tool location
    for tool in python3 curl gh oras railway ssh; do
        if ! location=$(type -P "$tool") || [[ ! -x "$location" ]]; then
            missing+=("$tool")
        fi
    done
    if (("${#missing[@]}")); then
        printf 'Missing required executables: %s\n' "${missing[*]}" >&2
        printf '%s\n' \
            'Install Python 3, curl, and OpenSSH client via your operating system package manager.' \
            'Install GitHub CLI from https://cli.github.com/ and Railway CLI from https://docs.railway.com/cli.' \
            'See docs/BUILD_DEPLOY.md for checksum-verified ORAS installation. Add installed tools to PATH.' >&2
        return 1
    fi
}
