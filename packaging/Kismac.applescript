-- Kismac.app: runs launch.py with no Terminal window. Quitting the app stops the
-- dashboard, which stops Kismet and restores Wi-Fi.
property launcher : ""
property logFile : ""

on run
	set supportFolder to POSIX path of (path to home folder) & "Library/Application Support/Kismet Terminal"
	set logFile to supportFolder & "/app.log"
	set codeFolder to POSIX path of (path to me) & "Contents/Resources/kismac"
	-- $PPID is this app; launch.py also stops if the app is force-quit.
	set launcher to do shell script "umask 077; mkdir -p " & quoted form of supportFolder & "; cd " & quoted form of codeFolder & ¬
		" && export PATH=/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin PYTHONDONTWRITEBYTECODE=1 && " & ¬
		"{ nohup python3 -u launch.py --app $PPID >" & quoted form of logFile & " 2>&1 </dev/null & echo $!; }"
end run

on isAlive()
	if launcher is "" then return false
	try
		do shell script "ps -p " & launcher & " -o command= | grep -q 'launch.py --app'"
		return true
	on error
		return false
	end try
end isAlive

-- Clicking the Dock icon brings the dashboard back if its tab was closed.
on reopen
	try
		set address to do shell script "grep -o 'http://127.0.0.1:[0-9]*/?k=[A-Za-z0-9_-]*' " & quoted form of logFile & " | tail -1"
		if address is not "" then open location address
	end try
end reopen

on idle
	if launcher is not "" and not isAlive() then
		set launcher to ""
		quit
	end if
	return 2
end idle

on quit
	if isAlive() then
		do shell script "kill -TERM " & launcher
		repeat 120 times
			if not isAlive() then exit repeat
			delay 0.5
		end repeat
	end if
	continue quit
end quit
