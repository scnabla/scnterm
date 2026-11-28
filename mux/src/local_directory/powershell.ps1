# ScnTerm 本地目录菜单。通过 PSReadLine 操作当前会话，按字面路径切换目录。
if (Get-Command Set-PSReadLineKeyHandler -ErrorAction SilentlyContinue) {
    function global:Send-ScnTermDirectoryValue($Name, $Value) {
        $encoded = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes([string]$Value))
        [Console]::Write(("{0}]1337;SetUserVar={1}={2}{3}" -f [char]27, $Name, $encoded, [char]7))
    }
    Set-PSReadLineKeyHandler -Chord 'Ctrl+x,Ctrl+g' -ErrorAction Stop -ScriptBlock {
        if (![IO.File]::Exists($env:SCNTERM_DIRECTORY_REQUEST)) { return }
        $lines = [IO.File]::ReadAllLines($env:SCNTERM_DIRECTORY_REQUEST)
        if ($lines.Count -ne 2) { return }
        $result = 'ok'
        $cwd = ''
        try {
            if ($lines[1]) { Set-Location -LiteralPath $lines[1] -ErrorAction Stop }
            $location = Get-Location
            if ($location.Provider.Name -eq 'FileSystem') { $cwd = $location.ProviderPath } else { $result = 'error' }
        } catch { $result = 'error' }
        Send-ScnTermDirectoryValue SCNTERM_LOCAL_DIRECTORY_REPLY ($lines[0] + ':' + $result + ':' + $cwd)
        if ($lines[1]) { [Microsoft.PowerShell.PSConsoleReadLine]::InvokePrompt() }
    }
    Send-ScnTermDirectoryValue SCNTERM_LOCAL_DIRECTORY_PID $PID
}
