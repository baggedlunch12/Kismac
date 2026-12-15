# Kismet Terminal shortcut. No password is stored here.
# Add to ~/.zshrc:  source /path/to/Kismac/start-kismet.zsh
typeset -g KISMAC_DIR="${${(%):-%x}:A:h}"
function start() {
    if [[ "$1" == "kismet" ]]; then
        shift
        "$KISMAC_DIR/Start Kismet.command" "$@"
    else
        print -u2 'Usage: start kismet [--web] [--server URL | --source SOURCE | --demo]'
        return 2
    fi
}
