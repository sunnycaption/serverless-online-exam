# Load AWS Academy Learner Lab credentials into the current PowerShell session.
#
# Usage, from the repository root in Windows PowerShell:
#   . .\scripts\set-aws-creds.ps1
#
# The leading dot matters: it dot-sources the script so the variables land in
# this session. Running .\scripts\set-aws-creds.ps1 starts a child process and
# the variables disappear with it.
#
# Where to get the values: Learner Lab -> "AWS Details" -> "Show" next to
# "AWS CLI". Copy the whole block starting with [default].
#
# The credentials are temporary and are reissued every lab session. Nothing is
# written to disk by this script.

Write-Host "Paste the Learner Lab AWS CLI block." -ForegroundColor Cyan
Write-Host "Finish with an empty line." -ForegroundColor Cyan

$lines = @()
while ($true) {
    $line = Read-Host
    if ([string]::IsNullOrWhiteSpace($line)) { break }
    $lines += $line
}

function Get-CredValue($key) {
    foreach ($line in $lines) {
        if ($line -match "^\s*$key\s*=\s*(.+)$") { return $Matches[1].Trim() }
    }
    return $null
}

$accessKey = Get-CredValue 'aws_access_key_id'
$secretKey = Get-CredValue 'aws_secret_access_key'
$sessionToken = Get-CredValue 'aws_session_token'

if (-not $accessKey -or -not $secretKey) {
    Write-Host "ERROR: aws_access_key_id / aws_secret_access_key not found in that text." -ForegroundColor Red
    return
}
if (-not $sessionToken) {
    Write-Host "WARNING: no aws_session_token found. Learner Lab credentials always include one;" -ForegroundColor Yellow
    Write-Host "         without it most calls fail with InvalidClientTokenId." -ForegroundColor Yellow
}

$env:AWS_ACCESS_KEY_ID = $accessKey
$env:AWS_SECRET_ACCESS_KEY = $secretKey
$env:AWS_SESSION_TOKEN = $sessionToken
if (-not $env:AWS_REGION) { $env:AWS_REGION = 'us-east-1' }
$env:AWS_DEFAULT_REGION = $env:AWS_REGION

Write-Host ""
Write-Host "Exported credentials for region $($env:AWS_REGION)." -ForegroundColor Green
Write-Host "Access key ends with: ...$($accessKey.Substring($accessKey.Length - 4))"
Write-Host ""

aws sts get-caller-identity --output table
if ($LASTEXITCODE -eq 0) {
    Write-Host "Authentication works. You can now run the deployment." -ForegroundColor Green
    Write-Host "On Windows, run the deployment from Git Bash or WSL:" -ForegroundColor Cyan
    Write-Host "  bash infra/deploy.sh"
} else {
    Write-Host "Authentication FAILED. The credentials are probably expired." -ForegroundColor Red
}
