# The README demo: `make demo` renders this to demo/demo.gif.
Output demo/demo.gif
Require research-buddy
Set Shell bash
Set FontSize 15
Set Width 1400
Set Height 760
Set Padding 20
Set Theme "Catppuccin Mocha"
Set TypingSpeed 28ms

Hide
Type "export REPO=$PWD PS1='$ ' && rm -rf /tmp/rb-demo && mkdir /tmp/rb-demo && cd /tmp/rb-demo && clear"
Enter
Show

Type "# Scaffold a project; an AI assistant then runs session zero:"
Enter
Type "research-buddy init heat-pumps"
Sleep 400ms
Enter
Sleep 2s
Hide
Type "python $REPO/demo/session_zero.py heat-pumps && cd heat-pumps/source && clear"
Enter
Sleep 1s
Show

Type "# Turn 2 is one command: queue row moves to the tracker, version bumps."
Enter
Type "research-buddy bump heat-pumps_v1.0-source.md Q-001 --apply"
Sleep 400ms
Enter
Sleep 2.5s

Type "# The change summary is generated, and append-only history is checked:"
Enter
Type "research-buddy diff-summary heat-pumps_v1.0-source.md heat-pumps_v1.1-source.md"
Sleep 400ms
Enter
Sleep 2.5s

Type "clear; research-buddy build heat-pumps_v1.1-source.md"
Sleep 400ms
Enter
Sleep 2.5s
Type "ls -lh ../*.html"
Sleep 400ms
Enter
Sleep 2.5s
