# Plexarm - the MCP Authorization header on Windows, minted at connect time from
# the token file in your own user folder. plexarm-headers.cmd runs this file.
#
# It prints one line of JSON on stdout and nothing else. Every path that cannot
# produce a real credential prints {} (no header), so Claude Code offers sign-in:
# it does not offer it while the helper supplies an Authorization header.
#
# Where it looks: %USERPROFILE%\.config\plexarm\token, a file only your account
# can read (Windows administrators aside).
#
# It never takes the token as an argument, never reads it from the environment,
# never writes it anywhere, and never contacts the network.
# -TokenOnly is how the plugin's session hooks read the same file: it prints the
# token alone, or nothing.
param([switch] $TokenOnly)
$ErrorActionPreference = 'Stop'

# Compiled in. The destination is not a parameter and never becomes one.
$Endpoint = 'https://api.plexarm.com/mcp'
function Write-Header([string] $value) {
    [Console]::Out.WriteLine('{"Authorization":"Bearer ' + $value + '"}')
    exit 0
}

# Diagnostics go to stderr, for a person running this by hand. Without a token
# no header is sent at all.
function Stop-Without([string] $reason) {
    [Console]::Error.WriteLine('plexarm: ' + $reason)
    if ($TokenOnly) { exit 0 }
    [Console]::Out.WriteLine('{}')
    exit 0
}

# 1. Where is this going? Answered before the file is opened.
if (-not $TokenOnly -and -not [string]::Equals($env:CLAUDE_CODE_MCP_SERVER_URL, $Endpoint, [StringComparison]::Ordinal)) {
    Stop-Without "refusing to mint a header for [$env:CLAUDE_CODE_MCP_SERVER_URL]. This helper authenticates $Endpoint and nothing else."
}

# True when an account other than the owner, SYSTEM or the administrators holds
# any of the rights in $mask. The groups here are the ones that mean "other people".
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
        Stop-Without "no Plexarm token found at $file, so no header is sent and Claude Code offers sign-in: run /mcp, choose plexarm, then Authenticate. To use a token instead, create one at https://plexarm.com/me and store it with /plexarm:connect."
    }

    # 2. Only a file nobody else can read or change, in a folder nobody else can change.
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

    # 3. What came back. ReadAllText also reads the encodings Windows tools write.
    $token = [IO.File]::ReadAllText($file) -replace '\s', ''
    if ($token -cnotmatch '^[A-Za-z0-9_.~-]+$') {
        Stop-Without 'the stored Plexarm token is empty or has characters a token never has. Store it again.'
    }
} catch {
    Stop-Without ('the token file could not be read: ' + $_.Exception.Message)
}
if ($TokenOnly) { [Console]::Out.WriteLine($token); exit 0 }
Write-Header $token
