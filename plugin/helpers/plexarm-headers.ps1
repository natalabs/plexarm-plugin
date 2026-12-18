# Plexarm - the MCP Authorization header on Windows. It reads the token file in your
# own user folder, %USERPROFILE%\.config\plexarm\token, and prints one line of JSON,
# or {} (no header) when there is no usable token. plexarm-headers.cmd runs this file.
# It checks the file's owner and permissions first. It does not contact the network.
# -TokenOnly is how the plugin's session hooks read the same file. It prints one
# line: `token <token>`, `none absent` when there is no token file, or
# `none unreadable` when there is one that cannot be used.
param([switch] $TokenOnly)
$ErrorActionPreference = 'Stop'

# Fixed in this file.
$Endpoint = 'https://api.plexarm.com/mcp'
function Write-Header([string] $value) {
    [Console]::Out.WriteLine('{"Authorization":"Bearer ' + $value + '"}')
    exit 0
}

# Diagnostics go to stderr. Without a token no header is sent.
function Stop-Without([string] $reason, [string] $answer = 'unreadable') {
    [Console]::Error.WriteLine('plexarm: ' + $reason)
    if ($TokenOnly) { [Console]::Out.WriteLine('none ' + $answer); exit 0 }
    [Console]::Out.WriteLine('{}')
    exit 0
}

# 1. The destination must be the fixed endpoint.
if (-not $TokenOnly -and -not [string]::Equals($env:CLAUDE_CODE_MCP_SERVER_URL, $Endpoint, [StringComparison]::Ordinal)) {
    Stop-Without "no header sent for [$env:CLAUDE_CODE_MCP_SERVER_URL]. This helper signs in to $Endpoint only."
}

# True when Everyone, Users or another broad group holds any of the rights in $mask.
function Test-Shared($acl, [int] $mask) {
    $sidType = [System.Security.Principal.SecurityIdentifier]
    foreach ($rule in $acl.GetAccessRules($true, $true, $sidType)) {
        if ($rule.AccessControlType -ne 'Allow') { continue }
        if ($rule.PropagationFlags -band [System.Security.AccessControl.PropagationFlags]::InheritOnly) { continue }
        $sid = $rule.IdentityReference.Value
        # Everyone, Anonymous, Authenticated Users, Interactive, Network, Users, Guests, Domain Users, Domain Guests
        if ($sid -notmatch '^(S-1-1-0|S-1-5-(2|4|7|11)|S-1-5-32-54[56]|S-1-5-21-.+-51[34])$') { continue }
        $rights = [int] $rule.FileSystemRights
        # A negative value is the generic-read bit; 0x10000000 is generic-all.
        if (($rights -band $mask) -or ($rights -band 0x10000000) -or ($rights -lt 0)) { return $true }
    }
    return $false
}

try {
    # The user folder comes from Windows, not from an environment variable.
    $userFolder = [Environment]::GetFolderPath('UserProfile')
    $folder = [IO.Path]::Combine($userFolder, '.config', 'plexarm')
    $file = [IO.Path]::Combine($folder, 'token')

    if (-not $userFolder -or -not [IO.File]::Exists($file)) {
        # Do not name the connect command here: on Windows it only describes the token.
        Stop-Without "no Plexarm token found at $file, so no header is sent and Claude Code offers sign-in: run /mcp, choose plexarm, then Authenticate. To use a token instead, create one at https://plexarm.com/me/tokens and save it in that file." 'absent'
    }

    # 2. Check the owner and permissions of the file, and the permissions of its folder.
    $acl = [IO.File]::GetAccessControl($file)
    $owner = $acl.GetOwner([System.Security.Principal.SecurityIdentifier]).Value
    $me = [System.Security.Principal.WindowsIdentity]::GetCurrent().User.Value
    if (@($me, 'S-1-5-18', 'S-1-5-32-544') -notcontains $owner) {
        Stop-Without "$file belongs to another account. Delete that file, then store the token again from your own account."
    }
    if (Test-Shared $acl 0xD0007) {
        Stop-Without "$file can be read or changed by other accounts. Remove their access in the file's Security settings."
    }
    if (Test-Shared ([IO.Directory]::GetAccessControl($folder)) 0xD0042) {
        Stop-Without "$folder can be changed by other accounts. Remove their access in the folder's Security settings."
    }

    # 3. ReadAllText also reads the encodings Windows tools write.
    $token = [IO.File]::ReadAllText($file) -replace '\s', ''
    if ($token -cnotmatch '^[A-Za-z0-9_.~-]+$') {
        Stop-Without 'the stored Plexarm token is empty or has characters a token never has. Store it again.'
    }
} catch {
    Stop-Without ('the token file could not be read: ' + $_.Exception.Message)
}
if ($TokenOnly) { [Console]::Out.WriteLine('token ' + $token); exit 0 }
Write-Header $token
