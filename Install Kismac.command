#!/bin/zsh
# Puts Kismac.app in Applications and the kismac command on your PATH.
# Run it again after updating to replace both.
set -e
cd -- "${0:A:h}"
id=io.github.baggedlunch12.kismac
if [[ -n "$1" ]]; then folder="${1:A}"
elif [[ -w /Applications ]]; then folder=/Applications
else folder="$HOME/Applications"; mkdir -p "$folder"; fi
app="$folder/Kismac.app"
if [[ -e "$app" && "$(defaults read "$app/Contents/Info" CFBundleIdentifier 2>/dev/null)" != "$id" ]]; then
    print -u2 "$app is a different app, so it was left alone. Move it and try again."; exit 1
fi
if pgrep -qf "launch.py --app"; then print -u2 'Kismac is open. Quit it, then run this again.'; exit 1; fi

work=$(mktemp -d); trap 'rm -rf "$work"' EXIT
new="$work/Kismac.app"
osacompile -s -o "$new" packaging/Kismac.applescript
resources="$new/Contents/Resources"
mkdir "$resources/kismac"
cp -R kismac *.py web "$resources/kismac/"
rm -f "$resources/applet.icns" "$resources/Assets.car"
cp packaging/AppIcon.icns "$resources/"
plist="$new/Contents/Info.plist"
plutil -remove CFBundleIconName "$plist" 2>/dev/null || true
# Drop the template's unused requests for the camera, contacts and so on
for key in ${(f)"$(plutil -convert json -o - "$plist" | grep -oE 'NS[A-Za-z]+UsageDescription')"}; do
    plutil -remove "$key" "$plist"
done
plutil -replace CFBundleIconFile -string AppIcon "$plist"
plutil -replace CFBundleIdentifier -string "$id" "$plist"
plutil -replace CFBundleName -string Kismac "$plist"
plutil -replace CFBundleShortVersionString -string 1.0 "$plist"
xattr -cr "$new"
codesign --force --sign - "$new" 2>/dev/null || { print -u2 "Could not sign the app."; exit 1; }
rm -rf "$app"
ditto "$new" "$app"
/System/Library/Frameworks/CoreServices.framework/Frameworks/LaunchServices.framework/Support/lsregister -f "$app"
print "Installed $app"
[[ -n "$1" ]] && exit 0

bin=
for choice in "$HOME/.local/bin" "$HOME/bin"; do
    if [[ -d "$choice" && ":$PATH:" == *":$choice:"* ]]; then bin="$choice"; break; fi
done
missing=
if [[ -z "$bin" ]]; then bin="$HOME/.local/bin"; mkdir -p "$bin"; missing=1; fi
if [[ -e "$bin/kismac" && ! -L "$bin/kismac" ]]; then
    print -u2 "$bin/kismac already exists, so the kismac command was not installed."; exit 1
fi
ln -sfn "$app/Contents/Resources/kismac/kismac" "$bin/kismac"
print "Installed the kismac command in $bin"
[[ -n "$missing" ]] && print "To use it, add this line to ~/.zshrc and open a new Terminal window:
  export PATH=\"$bin:\$PATH\""
print 'Open Kismac from Applications, Spotlight, or by typing: kismac'
