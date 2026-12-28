"""
SSH CA setup scripts — Windows PowerShell variants.
"""

from .script_quoting import ps_help_comment, ps_literal


# As setup_scripts._SSHD_EDIT: read by sshd -T, changed at the head of the file (the configuration Windows
# installs ends with a Match block), checked, and put back on any failure.
_SSHD_EDIT_WIN = r'''
# --- sshd configuration ---
if (-not (Test-Path $SshdConfig)) { throw "sshd_config not found at $SshdConfig" }
$SshdExe = @((Get-Command sshd.exe -ErrorAction SilentlyContinue).Source,
    (Join-Path $env:ProgramFiles 'OpenSSH\sshd.exe'),
    (Join-Path $env:WINDIR 'System32\OpenSSH\sshd.exe')) |
    Where-Object { $_ -and (Test-Path $_) } | Select-Object -First 1
if (-not $SshdExe) { throw "sshd.exe not found: nothing was changed" }
$backup = "$SshdConfig.bak.$(Get-Date -Format 'yyyyMMddHHmmss')"
$ConfigSaved = $null
$KeySaved = $null
$KeyCreated = $false

function Read-Sshd {
    # Through files: sshd.exe never ends when its errors go down a PowerShell pipe
    $out = [IO.Path]::GetTempFileName()
    $err = [IO.Path]::GetTempFileName()
    try {
        $p = Start-Process -FilePath $SshdExe -ArgumentList "-T -f `"$SshdConfig`"" -NoNewWindow -PassThru `
            -RedirectStandardOutput $out -RedirectStandardError $err
        [void]$p.Handle  # without it ExitCode stays empty
        if (-not $p.WaitForExit(30000)) { $p.Kill(); throw "sshd -T did not answer in 30 seconds" }
        $p.WaitForExit()
        if ($p.ExitCode -ne 0) { throw "sshd refuses the configuration: $(@(Get-Content $err -Encoding UTF8) -join ' ')" }
        return @(Get-Content $out -Encoding UTF8)
    } finally {
        Remove-Item $out, $err -Force -ErrorAction SilentlyContinue
    }
}

# The value sshd uses for a keyword outside any Match block, $null when it has none
function Get-SshdValue($Keyword) {
    foreach ($line in Read-Sshd) {
        if ($line -like "$Keyword *") {
            $value = $line.Substring($Keyword.Length + 1).Trim()
            if ($value -eq 'none') { return $null }
            return ($value -replace '__PROGRAMDATA__', $env:ProgramData) -replace '/', '\'
        }
    }
    return $null
}

function Test-CaKey($File) {
    if (-not (Test-Path $File)) { return $false }
    $type, $blob = ($CaPubKey.Trim() -split '\s+')[0, 1]
    foreach ($line in Get-Content $File) {
        if ($line -notmatch '^\s*#' -and " $line " -clike "* $type $blob *") { return $true }
    }
    return $false
}

# The key joins those of the file, one per line
function Add-CaKey($File) {
    if (Test-CaKey $File) { Write-Ok "The CA key is already in $File"; return }
    if ($DryRun) { Write-Info "Would add the CA key to $File, keeping the keys it holds"; return }
    if (Test-Path $File) {
        $script:KeySaved = [IO.File]::ReadAllBytes($File)
        $end = if ($KeySaved.Length -and $KeySaved[-1] -ne 10) { "`r`n" } else { '' }
        [IO.File]::WriteAllBytes($File, [byte[]]($KeySaved + [Text.Encoding]::UTF8.GetBytes($end + $CaPubKey.Trim() + "`r`n")))
    } else {
        New-Item -ItemType Directory -Path (Split-Path $File) -Force | Out-Null
        $script:KeyCreated = $true
        [IO.File]::WriteAllText($File, $CaPubKey.Trim() + "`r`n")
        # SYSTEM and Administrators only, by SID: their names depend on the language of Windows
        $acl = Get-Acl $File
        $acl.SetAccessRuleProtection($true, $false)
        $acl.Access | ForEach-Object { [void]$acl.RemoveAccessRule($_) }
        foreach ($sid in @('S-1-5-18', 'S-1-5-32-544')) {
            $who = New-Object System.Security.Principal.SecurityIdentifier($sid)
            $acl.AddAccessRule((New-Object System.Security.AccessControl.FileSystemAccessRule($who, 'FullControl', 'Allow')))
        }
        Set-Acl -Path $File -AclObject $acl
    }
    Write-Ok "CA key added to $File"
}

# Before every other line, so in no Match block
function Add-OnTop($Lines) {
    if ($DryRun) {
        Write-Info "Would add at the top of ${SshdConfig}:"
        $Lines | ForEach-Object { Write-Info "  $_" }
        return
    }
    Copy-Item -Path $SshdConfig -Destination $backup
    Write-Ok "Backup created: $backup"
    # Bytes, not text: the comments of the file may be in another encoding than UTF-8
    $script:ConfigSaved = [IO.File]::ReadAllBytes($SshdConfig)
    $head = [Text.Encoding]::UTF8.GetBytes("# Added by the UCM setup script`r`n" + ($Lines -join "`r`n") + "`r`n`r`n")
    $mark = [Text.Encoding]::UTF8.GetPreamble()
    $from = if ($ConfigSaved.Length -ge 3 -and -not (Compare-Object $ConfigSaved[0..2] $mark -SyncWindow 0)) { 3 } else { 0 }
    $rest = New-Object byte[] ($ConfigSaved.Length - $from)
    [Array]::Copy($ConfigSaved, $from, $rest, 0, $rest.Length)
    [IO.File]::WriteAllBytes($SshdConfig, [byte[]]($head + $rest))
    Write-Ok "Added at the top of $SshdConfig"
}

# Whether $File holds $Bytes again, untouched when it still does
function Restore-Bytes($File, $Bytes) {
    try { if ([Convert]::ToBase64String([IO.File]::ReadAllBytes($File)) -ceq [Convert]::ToBase64String($Bytes)) { return $true } } catch { }
    try { [IO.File]::WriteAllBytes($File, $Bytes); return $true } catch { return $false }
}

# Each file on its own: one that cannot be written must not keep the other from its former content
function Restore-Files($File) {
    $failed = @()
    if ($null -ne $ConfigSaved -and -not (Restore-Bytes $SshdConfig $ConfigSaved)) { $failed += "$SshdConfig (copy: $backup)" }
    if ($null -ne $KeySaved -and -not (Restore-Bytes $File $KeySaved)) { $failed += $File }
    if ($KeyCreated -and (Test-Path $File)) { try { Remove-Item $File -Force -ErrorAction Stop } catch { $failed += $File } }
    if ($failed) { Write-Err "Not put back: $($failed -join ', '). sshd was not restarted." }
    else { Write-Err "The previous files are back, sshd was not restarted." }
}

[void](Read-Sshd)
$CaPubKey = @'
@@CA_PUB_KEY@@
'@
'''


def _user_ca_script_windows(pub_key, descr):
    # The key sits in a literal here-string, the description in a help line and a literal
    sshd_edit = _SSHD_EDIT_WIN.replace('@@CA_PUB_KEY@@', pub_key)
    ca_label, ps_label = ps_help_comment(descr), ps_literal(descr)
    return rf'''<#
.SYNOPSIS
    SSH User CA Trust Setup Script (Windows OpenSSH Server)
    CA: {ca_label}
    Generated by UCM (Ultimate Certificate Manager)

.DESCRIPTION
    Configures the Windows OpenSSH Server (sshd) to trust user certificates
    signed by the above CA. Writes the CA public key to ProgramData\ssh\ssh_ca_keys
    and adds TrustedUserCAKeys + AuthorizedPrincipalsFile directives to sshd_config.

    Run from an elevated PowerShell prompt.

.PARAMETER DryRun
    Preview what would change without modifying any file or service.

.PARAMETER NonInteractive
    Skip all prompts (OpenSSH install, end pause). Use in CI/automation.

.PARAMETER NoPause
    Do not pause at the end (default is to pause so the window stays open).

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File .\ssh_ca_setup.ps1
    powershell -ExecutionPolicy Bypass -File .\ssh_ca_setup.ps1 -DryRun
    powershell -ExecutionPolicy Bypass -File .\ssh_ca_setup.ps1 -NonInteractive -NoPause
#>

[CmdletBinding()]
param(
    [switch]$DryRun,
    [switch]$NonInteractive,
    [switch]$NoPause
)

$ErrorActionPreference = 'Stop'

# --- Helpers ---
function Write-Info  ($msg) {{ Write-Host "[INFO]  $msg" -ForegroundColor Cyan }}
function Write-Ok    ($msg) {{ Write-Host "[OK]    $msg" -ForegroundColor Green }}
function Write-Warn2 ($msg) {{ Write-Host "[WARN]  $msg" -ForegroundColor Yellow }}
function Write-Err   ($msg) {{ Write-Host "[ERROR] $msg" -ForegroundColor Red }}

function Pause-IfInteractive {{
    param([string]$Message = 'Press Enter to close this window...')
    if ($NoPause -or $NonInteractive) {{ return }}
    try {{ Read-Host -Prompt $Message | Out-Null }} catch {{ Start-Sleep -Seconds 30 }}
}}

# --- Transcript log (always-on so output survives even if window closes) ---
$LogFile = Join-Path $env:TEMP ("ucm_ssh_user_ca_setup_" + (Get-Date -Format 'yyyyMMdd_HHmmss') + ".log")
try {{ Start-Transcript -Path $LogFile -Force | Out-Null }} catch {{ }}
Write-Host "Log file: $LogFile" -ForegroundColor DarkGray

$ScriptFailed = $false
try {{

# --- Configuration ---
$SshDir         = Join-Path $env:ProgramData 'ssh'
$CaKeyDir       = Join-Path $SshDir 'ssh_ca_keys'
$CaKeyFile      = Join-Path $CaKeyDir 'user_ca.pub'
$SshdConfig     = Join-Path $SshDir 'sshd_config'
$PrincipalsDir  = Join-Path $SshDir 'auth_principals'

# --- Admin check ---
$identity  = [Security.Principal.WindowsIdentity]::GetCurrent()
$principal = New-Object Security.Principal.WindowsPrincipal($identity)
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {{
    Write-Err "This script must be run as Administrator."
    Write-Info "Right-click PowerShell -> Run as Administrator, then re-run this script."
    throw "Not running as Administrator"
}}

Write-Host "========================================" -ForegroundColor White
Write-Host "SSH User CA Trust Setup (Windows)"      -ForegroundColor White
Write-Host ('CA: ' + {ps_label})
if ($DryRun) {{
    Write-Host ">>> DRY RUN - no changes will be made <<<" -ForegroundColor Yellow
}}
Write-Host "========================================" -ForegroundColor White
Write-Host ""

# --- Pre-flight: detect existing OpenSSH Server install (FoD or winget) ---
$sshdSvc = Get-Service -Name sshd -ErrorAction SilentlyContinue
$fodInstalled = $false
$wingetInstalled = $false
try {{
    $cap = Get-WindowsCapability -Online -Name 'OpenSSH.Server~~~~0.0.1.0' -ErrorAction SilentlyContinue
    if ($cap -and $cap.State -eq 'Installed') {{ $fodInstalled = $true }}
}} catch {{ }}
$wingetSshdPath = Join-Path $env:ProgramFiles 'OpenSSH\sshd.exe'
if (Test-Path $wingetSshdPath) {{ $wingetInstalled = $true }}

if ($fodInstalled) {{
    Write-Info "Detected OpenSSH Server install: Windows Features-on-Demand"
    Write-Info "  Binary: $env:WINDIR\System32\OpenSSH\sshd.exe"
}}
if ($wingetInstalled) {{
    Write-Info "Detected OpenSSH Server install: winget / standalone"
    Write-Info "  Binary: $wingetSshdPath"
}}
Write-Info "CA public key will be installed to: $CaKeyFile"
Write-Info "sshd_config will be updated at:    $SshdConfig"

if (-not ($fodInstalled -or $wingetInstalled -or $sshdSvc)) {{
    Write-Warn2 "OpenSSH Server is not installed (neither FoD nor winget detected)."
    $doInstall = $false
    if ($DryRun) {{
        Write-Info "Would offer to install OpenSSH.Server via Features-on-Demand (skipped in -DryRun)."
    }} elseif ($NonInteractive) {{
        Write-Err "OpenSSH Server is missing and -NonInteractive was supplied."
        Write-Info "Install manually with one of:"
        Write-Info "  Add-WindowsCapability -Online -Name OpenSSH.Server~~~~0.0.1.0"
        Write-Info "  winget install Microsoft.OpenSSH.Beta"
        Write-Info "Then: Set-Service -Name sshd -StartupType 'Automatic'; Start-Service sshd"
        throw "OpenSSH Server missing"
    }} else {{
        $resp = Read-Host "Install OpenSSH Server via Features-on-Demand now? [Y/n]"
        if ($resp -eq '' -or $resp -match '^[Yy]') {{ $doInstall = $true }}
    }}
    if ($doInstall) {{
        Write-Info "Installing OpenSSH.Server via Add-WindowsCapability (this may take 1-2 minutes)..."
        try {{
            Add-WindowsCapability -Online -Name OpenSSH.Server~~~~0.0.1.0 -ErrorAction Stop | Out-Null
        }} catch {{
            $errMsg = $_.Exception.Message
            Write-Err "Add-WindowsCapability failed: $errMsg"
            Write-Host ""
            Write-Host "---- Diagnostic ----" -ForegroundColor Yellow
            if ($errMsg -match '0x8024500c|WU_E_PT_WMT_MISSING') {{
                Write-Host "Cause: 0x8024500c (WU_E_PT_WMT_MISSING)" -ForegroundColor Yellow
                Write-Host "  This machine is configured to use WSUS (group policy), but the WSUS server"
                Write-Host "  does not host the OpenSSH Features-on-Demand source, so Windows refuses to"
                Write-Host "  download it from Microsoft Update."
            }} elseif ($errMsg -match '0x800f0954') {{
                Write-Host "Cause: 0x800f0954 (CBS_E_INVALID_WINDOWS_UPDATE_COUNT_WSUS)" -ForegroundColor Yellow
                Write-Host "  Group policy forbids reaching Microsoft Update for Features-on-Demand."
            }} elseif ($errMsg -match '0x80240438|0x8024402c|0x80072ee2|0x80072efd') {{
                Write-Host "Cause: Windows Update / WSUS connectivity error ($errMsg)" -ForegroundColor Yellow
                Write-Host "  The Windows Update client cannot reach its configured update source."
            }} else {{
                Write-Host "Cause: see error message above." -ForegroundColor Yellow
            }}
            $regAU = 'HKLM:\SOFTWARE\Policies\Microsoft\Windows\WindowsUpdate\AU'
            $useWUServer = (Get-ItemProperty -Path $regAU -Name UseWUServer -ErrorAction SilentlyContinue).UseWUServer
            $wuServer = (Get-ItemProperty -Path 'HKLM:\SOFTWARE\Policies\Microsoft\Windows\WindowsUpdate' -Name WUServer -ErrorAction SilentlyContinue).WUServer
            if ($useWUServer -eq 1) {{
                Write-Host ("  Detected WSUS policy: UseWUServer=1, WUServer={0}" -f $wuServer)
            }} else {{
                Write-Host "  No WSUS policy detected (UseWUServer != 1)."
            }}
            Write-Host ""
            Write-Host "Resolution options (ask your Windows / AD team, do NOT bypass policy yourself):" -ForegroundColor Cyan
            Write-Host "  1. Ask the WSUS admin to approve the OpenSSH FoD package, OR enable the policy"
            Write-Host "     'Specify settings for optional component installation and component repair'"
            Write-Host "     with 'Download repair content ... directly from Windows Update' enabled"
            Write-Host "     (Computer Config > Admin Templates > System)."
            Write-Host "  2. Install offline from a Features-on-Demand ISO matching this Windows build:"
            Write-Host "     Add-WindowsCapability -Online -Name OpenSSH.Server~~~~0.0.1.0 -Source <FoD-ISO>\LanguagesAndOptionalFeatures"
            Write-Host "  3. Install OpenSSH Server manually via Settings > Apps > Optional features."
            Write-Host "Re-run this script once OpenSSH Server is installed and running."
            Write-Host "--------------------" -ForegroundColor Yellow
            throw
        }}
        Set-Service -Name sshd -StartupType 'Automatic'
        Start-Service sshd
        if (-not (Get-NetFirewallRule -Name 'OpenSSH-Server-In-TCP' -ErrorAction SilentlyContinue)) {{
            try {{
                New-NetFirewallRule -Name 'OpenSSH-Server-In-TCP' -DisplayName 'OpenSSH Server (sshd)' `
                    -Enabled True -Direction Inbound -Protocol TCP -Action Allow -LocalPort 22 | Out-Null
                Write-Ok "Firewall rule added (TCP/22 inbound)"
            }} catch {{
                Write-Warn2 "Could not create firewall rule: $_"
            }}
        }}
        $sshdSvc = Get-Service -Name sshd
        Write-Ok "OpenSSH Server installed and started"
    }} elseif (-not $DryRun) {{
        throw "OpenSSH Server is required. Install it and re-run this script."
    }}
}} elseif ($sshdSvc) {{
    Write-Info "sshd service detected (status: $($sshdSvc.Status))"
}} else {{
    Write-Warn2 "OpenSSH binaries detected but sshd service is not registered."
    Write-Info "Run: Set-Service -Name sshd -StartupType 'Automatic'; Start-Service sshd"
}}

{sshd_edit}
try {{
    # --- Step 1: Add the CA key to those sshd trusts ---
    $trusted = Get-SshdValue 'trustedusercakeys'
    if ($trusted) {{
        $CaKeyFile = $trusted
        Write-Info "sshd already trusts the CA keys of $CaKeyFile"
    }}
    Add-CaKey $CaKeyFile

    # --- Step 2: Make sshd read them, for every user ---
    if (-not $trusted) {{
        $lines = @("TrustedUserCAKeys `"$CaKeyFile`"")
        # Not beside a trust already in place: a user without a principals file would lose their login
        if (Get-SshdValue 'authorizedprincipalsfile') {{
            Write-Ok "AuthorizedPrincipalsFile is already set"
        }} else {{
            $lines += "AuthorizedPrincipalsFile `"$PrincipalsDir\%u`""
            if (-not $DryRun) {{ New-Item -ItemType Directory -Path $PrincipalsDir -Force | Out-Null }}
        }}
        Add-OnTop $lines
    }}

    # --- Step 3: Check what sshd reads ---
    if (-not $DryRun) {{
        if ((Get-SshdValue 'trustedusercakeys') -ne $CaKeyFile -or -not (Test-CaKey $CaKeyFile)) {{
            throw "sshd -T does not show the CA as trusted"
        }}
        Write-Ok "sshd trusts the CA (checked with sshd -T)"
    }}
}} catch {{
    Restore-Files $CaKeyFile
    throw
}}
$PrincipalsFile = Get-SshdValue 'authorizedprincipalsfile'

# --- Step 4: Restart sshd ---
if (-not $DryRun) {{
    Restart-Service -Name sshd -Force
    Write-Ok "sshd restarted"
}}

Write-Host ""
Write-Host "========================================" -ForegroundColor White
if ($DryRun) {{
    Write-Host "Dry run complete - no changes were made." -ForegroundColor Yellow
}} else {{
    Write-Host "Setup complete!" -ForegroundColor Green
}}
Write-Host "========================================" -ForegroundColor White
Write-Host ""

if (-not $DryRun) {{
    Write-Info "Next steps:"
    if ($PrincipalsFile) {{
        Write-Info "  1. List the principals of each user, one per line, in: $PrincipalsFile (%u is the user)"
    }} else {{
        Write-Info "  1. Sign user keys with their login name as principal"
    }}
    Write-Info "  2. Users can then log in with a certificate signed by this CA"
}}

}} catch {{
    $ScriptFailed = $true
    Write-Host ""
    Write-Err "Setup FAILED: $_"
    if ($_.ScriptStackTrace) {{
        Write-Host $_.ScriptStackTrace -ForegroundColor DarkGray
    }}
    Write-Host ""
    Write-Info "Full log saved to: $LogFile"
}} finally {{
    try {{ Stop-Transcript | Out-Null }} catch {{ }}
    Write-Host ""
    if ($ScriptFailed) {{
        Pause-IfInteractive 'An error occurred. Press Enter to close this window...'
        exit 1
    }} else {{
        Pause-IfInteractive
    }}
}}
'''


def _host_ca_script_windows(pub_key, descr, hostname):
    sshd_edit = _SSHD_EDIT_WIN.replace('@@CA_PUB_KEY@@', pub_key)
    ca_label, ps_label = ps_help_comment(descr), ps_literal(descr)
    hostname_init = ps_literal(hostname or '')
    return rf'''<#
.SYNOPSIS
    SSH Host CA Trust Setup Script (Windows OpenSSH Server)
    CA: {ca_label}
    Generated by UCM (Ultimate Certificate Manager)

.DESCRIPTION
    Configures the Windows OpenSSH Server to present a host certificate signed
    by the above CA. The host key signing itself must be performed via UCM
    (the CA private key is not exposed); this script prepares everything else
    and adds the HostCertificate directive once the cert is in place.

.PARAMETER DryRun
    Preview without modifying anything.

.PARAMETER NonInteractive
    Skip all prompts (OpenSSH install, end pause). Use in CI/automation.

.PARAMETER NoPause
    Do not pause at the end (default is to pause so the window stays open).

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File .\ssh_ca_setup.ps1
#>

[CmdletBinding()]
param(
    [switch]$DryRun,
    [switch]$NonInteractive,
    [switch]$NoPause
)

$ErrorActionPreference = 'Stop'

function Write-Info  ($msg) {{ Write-Host "[INFO]  $msg" -ForegroundColor Cyan }}
function Write-Ok    ($msg) {{ Write-Host "[OK]    $msg" -ForegroundColor Green }}
function Write-Warn2 ($msg) {{ Write-Host "[WARN]  $msg" -ForegroundColor Yellow }}
function Write-Err   ($msg) {{ Write-Host "[ERROR] $msg" -ForegroundColor Red }}

function Pause-IfInteractive {{
    param([string]$Message = 'Press Enter to close this window...')
    if ($NoPause -or $NonInteractive) {{ return }}
    try {{ Read-Host -Prompt $Message | Out-Null }} catch {{ Start-Sleep -Seconds 30 }}
}}

# --- Transcript log (always-on so output survives even if window closes) ---
$LogFile = Join-Path $env:TEMP ("ucm_ssh_host_ca_setup_" + (Get-Date -Format 'yyyyMMdd_HHmmss') + ".log")
try {{ Start-Transcript -Path $LogFile -Force | Out-Null }} catch {{ }}
Write-Host "Log file: $LogFile" -ForegroundColor DarkGray

$ScriptFailed = $false
try {{

# --- Configuration ---
$SshDir     = Join-Path $env:ProgramData 'ssh'
$CaKeyDir   = Join-Path $SshDir 'ssh_ca_keys'
$CaKeyFile  = Join-Path $CaKeyDir 'host_ca.pub'
$SshdConfig = Join-Path $SshDir 'sshd_config'
$Hostname   = {hostname_init}

# --- Admin check ---
$identity  = [Security.Principal.WindowsIdentity]::GetCurrent()
$principal = New-Object Security.Principal.WindowsPrincipal($identity)
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {{
    Write-Err "This script must be run as Administrator."
    Write-Info "Right-click PowerShell -> Run as Administrator, then re-run this script."
    throw "Not running as Administrator"
}}

if (-not $Hostname) {{
    try {{ $Hostname = [System.Net.Dns]::GetHostByName($env:COMPUTERNAME).HostName }} catch {{ $Hostname = $env:COMPUTERNAME }}
}}

Write-Host "========================================" -ForegroundColor White
Write-Host "SSH Host CA Trust Setup (Windows)"      -ForegroundColor White
Write-Host ('CA:   ' + {ps_label})
Write-Host "Host: $Hostname"
if ($DryRun) {{
    Write-Host ">>> DRY RUN - no changes will be made <<<" -ForegroundColor Yellow
}}
Write-Host "========================================" -ForegroundColor White
Write-Host ""

$sshdSvc = Get-Service -Name sshd -ErrorAction SilentlyContinue
$fodInstalled = $false
$wingetInstalled = $false
try {{
    $cap = Get-WindowsCapability -Online -Name 'OpenSSH.Server~~~~0.0.1.0' -ErrorAction SilentlyContinue
    if ($cap -and $cap.State -eq 'Installed') {{ $fodInstalled = $true }}
}} catch {{ }}
$wingetSshdPath = Join-Path $env:ProgramFiles 'OpenSSH\sshd.exe'
if (Test-Path $wingetSshdPath) {{ $wingetInstalled = $true }}

if ($fodInstalled) {{
    Write-Info "Detected OpenSSH Server install: Windows Features-on-Demand"
    Write-Info "  Binary: $env:WINDIR\System32\OpenSSH\sshd.exe"
}}
if ($wingetInstalled) {{
    Write-Info "Detected OpenSSH Server install: winget / standalone"
    Write-Info "  Binary: $wingetSshdPath"
}}
Write-Info "CA public key will be installed to: $CaKeyFile"
Write-Info "sshd_config will be updated at:    $SshdConfig"

if (-not ($fodInstalled -or $wingetInstalled -or $sshdSvc)) {{
    Write-Warn2 "OpenSSH Server is not installed (neither FoD nor winget detected)."
    $doInstall = $false
    if ($DryRun) {{
        Write-Info "Would offer to install OpenSSH.Server via Features-on-Demand (skipped in -DryRun)."
    }} elseif ($NonInteractive) {{
        Write-Err "OpenSSH Server is missing and -NonInteractive was supplied."
        Write-Info "Install manually with one of:"
        Write-Info "  Add-WindowsCapability -Online -Name OpenSSH.Server~~~~0.0.1.0"
        Write-Info "  winget install Microsoft.OpenSSH.Beta"
        throw "OpenSSH Server missing"
    }} else {{
        $resp = Read-Host "Install OpenSSH Server via Features-on-Demand now? [Y/n]"
        if ($resp -eq '' -or $resp -match '^[Yy]') {{ $doInstall = $true }}
    }}
    if ($doInstall) {{
        Write-Info "Installing OpenSSH.Server via Add-WindowsCapability (this may take 1-2 minutes)..."
        try {{
            Add-WindowsCapability -Online -Name OpenSSH.Server~~~~0.0.1.0 -ErrorAction Stop | Out-Null
        }} catch {{
            $errMsg = $_.Exception.Message
            Write-Err "Add-WindowsCapability failed: $errMsg"
            Write-Host ""
            Write-Host "---- Diagnostic ----" -ForegroundColor Yellow
            if ($errMsg -match '0x8024500c|WU_E_PT_WMT_MISSING') {{
                Write-Host "Cause: 0x8024500c (WU_E_PT_WMT_MISSING)" -ForegroundColor Yellow
                Write-Host "  This machine is configured to use WSUS (group policy), but the WSUS server"
                Write-Host "  does not host the OpenSSH Features-on-Demand source, so Windows refuses to"
                Write-Host "  download it from Microsoft Update."
            }} elseif ($errMsg -match '0x800f0954') {{
                Write-Host "Cause: 0x800f0954 (CBS_E_INVALID_WINDOWS_UPDATE_COUNT_WSUS)" -ForegroundColor Yellow
                Write-Host "  Group policy forbids reaching Microsoft Update for Features-on-Demand."
            }} elseif ($errMsg -match '0x80240438|0x8024402c|0x80072ee2|0x80072efd') {{
                Write-Host "Cause: Windows Update / WSUS connectivity error ($errMsg)" -ForegroundColor Yellow
                Write-Host "  The Windows Update client cannot reach its configured update source."
            }} else {{
                Write-Host "Cause: see error message above." -ForegroundColor Yellow
            }}
            $regAU = 'HKLM:\SOFTWARE\Policies\Microsoft\Windows\WindowsUpdate\AU'
            $useWUServer = (Get-ItemProperty -Path $regAU -Name UseWUServer -ErrorAction SilentlyContinue).UseWUServer
            $wuServer = (Get-ItemProperty -Path 'HKLM:\SOFTWARE\Policies\Microsoft\Windows\WindowsUpdate' -Name WUServer -ErrorAction SilentlyContinue).WUServer
            if ($useWUServer -eq 1) {{
                Write-Host ("  Detected WSUS policy: UseWUServer=1, WUServer={0}" -f $wuServer)
            }} else {{
                Write-Host "  No WSUS policy detected (UseWUServer != 1)."
            }}
            Write-Host ""
            Write-Host "Resolution options (ask your Windows / AD team, do NOT bypass policy yourself):" -ForegroundColor Cyan
            Write-Host "  1. Ask the WSUS admin to approve the OpenSSH FoD package, OR enable the policy"
            Write-Host "     'Specify settings for optional component installation and component repair'"
            Write-Host "     with 'Download repair content ... directly from Windows Update' enabled"
            Write-Host "     (Computer Config > Admin Templates > System)."
            Write-Host "  2. Install offline from a Features-on-Demand ISO matching this Windows build:"
            Write-Host "     Add-WindowsCapability -Online -Name OpenSSH.Server~~~~0.0.1.0 -Source <FoD-ISO>\LanguagesAndOptionalFeatures"
            Write-Host "  3. Install OpenSSH Server manually via Settings > Apps > Optional features."
            Write-Host "Re-run this script once OpenSSH Server is installed and running."
            Write-Host "--------------------" -ForegroundColor Yellow
            throw
        }}
        Set-Service -Name sshd -StartupType 'Automatic'
        Start-Service sshd
        if (-not (Get-NetFirewallRule -Name 'OpenSSH-Server-In-TCP' -ErrorAction SilentlyContinue)) {{
            try {{
                New-NetFirewallRule -Name 'OpenSSH-Server-In-TCP' -DisplayName 'OpenSSH Server (sshd)' `
                    -Enabled True -Direction Inbound -Protocol TCP -Action Allow -LocalPort 22 | Out-Null
                Write-Ok "Firewall rule added (TCP/22 inbound)"
            }} catch {{
                Write-Warn2 "Could not create firewall rule: $_"
            }}
        }}
        $sshdSvc = Get-Service -Name sshd
        Write-Ok "OpenSSH Server installed and started"
    }} elseif (-not $DryRun) {{
        throw "OpenSSH Server is required. Install it and re-run this script."
    }}
}} elseif ($sshdSvc) {{
    Write-Info "sshd service detected (status: $($sshdSvc.Status))"
}} else {{
    Write-Warn2 "OpenSSH binaries detected but sshd service is not registered."
    Write-Info "Run: Set-Service -Name sshd -StartupType 'Automatic'; Start-Service sshd"
}}

{sshd_edit}
# --- Step 1: Locate a host key ---
$hostKey = $null
foreach ($kt in @('ed25519','ecdsa','rsa')) {{
    $candidate = Join-Path $SshDir "ssh_host_${{kt}}_key.pub"
    if (Test-Path $candidate) {{
        $hostKey = Join-Path $SshDir "ssh_host_${{kt}}_key"
        break
    }}
}}
if (-not $hostKey) {{
    Write-Err "No SSH host key found in $SshDir."
    Write-Info "Generate with: ssh-keygen -A"
    exit 1
}}
$certFile = "$hostKey-cert.pub"
Write-Info "Found host key: $hostKey"

if (Test-Path $certFile) {{
    Write-Warn2 "Host certificate already exists: $certFile"
    Write-Warn2 "If you want to re-sign, remove it first and re-run this script."
}} else {{
    Write-Host ""
    Write-Warn2 "Host key signing requires the CA private key, which is managed by UCM."
    Write-Info "Sign via UCM:"
    Write-Info "  1. Copy the host public key to a workstation: $hostKey.pub"
    Write-Info "  2. UCM > SSH > Certificates > Sign Host Key"
    Write-Info "  3. Principals: $Hostname"
    Write-Info "  4. Place the resulting cert at: $certFile"
    Write-Host ""
}}

try {{
    # --- Step 2: Keep the CA key, for the known_hosts of the clients ---
    Add-CaKey $CaKeyFile

    # --- Step 3: Make sshd present the certificate ---
    $current = Get-SshdValue 'hostcertificate'
    if (-not $current) {{
        Add-OnTop @("HostCertificate `"$certFile`"")
        if (-not $DryRun -and (Get-SshdValue 'hostcertificate') -ne $certFile) {{ throw "sshd -T does not show the host certificate" }}
    }} elseif ($current -eq $certFile) {{
        Write-Ok "sshd already presents $certFile"
    }} else {{
        Write-Warn2 "sshd already presents another host certificate: $current"
        Write-Warn2 "It is kept. Add the new one yourself if this server needs both."
    }}
}} catch {{
    Restore-Files $CaKeyFile
    throw
}}

# --- Step 4: Restart sshd if the certificate is in place ---
if (-not $DryRun) {{
    if (Test-Path $certFile) {{
        Restart-Service -Name sshd -Force
        Write-Ok "sshd restarted"
    }} else {{
        Write-Warn2 "Skipping sshd restart - host certificate not present yet."
        Write-Warn2 "Sign the host key in UCM, place the cert, then: Restart-Service sshd"
    }}
}}

Write-Host ""
Write-Host "========================================" -ForegroundColor White
if ($DryRun) {{
    Write-Host "Dry run complete - no changes were made." -ForegroundColor Yellow
}} else {{
    Write-Host "Setup complete!" -ForegroundColor Green
}}
Write-Host "========================================" -ForegroundColor White
Write-Host ""

Write-Info "Clients should add to their known_hosts:"
Write-Info "  @cert-authority * $($CaPubKey.Trim())"

}} catch {{
    $ScriptFailed = $true
    Write-Host ""
    Write-Err "Setup FAILED: $_"
    if ($_.ScriptStackTrace) {{
        Write-Host $_.ScriptStackTrace -ForegroundColor DarkGray
    }}
    Write-Host ""
    Write-Info "Full log saved to: $LogFile"
}} finally {{
    try {{ Stop-Transcript | Out-Null }} catch {{ }}
    Write-Host ""
    if ($ScriptFailed) {{
        Pause-IfInteractive 'An error occurred. Press Enter to close this window...'
        exit 1
    }} else {{
        Pause-IfInteractive
    }}
}}
'''
