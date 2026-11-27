"""Search terminal applications and rendering libraries for recent cross-workflow repairs."""
from discover_library_cohort import run_cohort

REPOSITORIES = """
Textualize/rich Textualize/textual Textualize/textual-dev Textualize/rich-cli
joerick/pyinstrument prompt-toolkit/python-prompt-toolkit python-trio/asyncclick
pallets/click fastapi/typer jquast/blessed facelessuser/wcmatch
charmbracelet/bubbletea charmbracelet/lipgloss charmbracelet/bubbles
charmbracelet/glamour charmbracelet/glow charmbracelet/huh charmbracelet/x
charmbracelet/gum charmbracelet/log charmbracelet/crush
rivo/tview gdamore/tcell tdewolff/minify muesli/termenv
ratatui/ratatui crossterm-rs/crossterm
console-rs/console console-rs/indicatif console-rs/dialoguer
clap-rs/clap BurntSushi/ripgrep sharkdp/bat sharkdp/fd
sharkdp/hyperfine sharkdp/hexyl nushell/nushell eza-community/eza
dandavison/delta jesseduffield/lazygit jesseduffield/lazydocker
chmln/sd junegunn/fzf GoogleContainerTools/skaffold zellij-org/zellij
fish-shell/fish-shell nushell/reedline atuinsh/atuin starship/starship
alacritty/alacritty kovidgoyal/kitty wezterm/wezterm
microsoft/terminal xtermjs/xterm.js vadimdemedes/ink chalk/chalk
sindresorhus/ora sindresorhus/cli-spinners sindresorhus/log-update
SBoudrias/Inquirer.js tj/commander.js yargs/yargs oclif/core
SpectreConsole/spectre.console tui-cs/Terminal.Gui
""".split()

if __name__=='__main__':
    run_cohort(REPOSITORIES,'terminal-tooling')
