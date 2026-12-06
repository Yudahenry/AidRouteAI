# Writes OPENROUTER_API_KEY into the repo's .env from hidden keyboard input. The key is never echoed.
# Usage (from the repo root):  & .\scripts\set_openrouter_key.ps1
$secure = Read-Host 'Paste your OpenRouter API key (input hidden), then press Enter' -AsSecureString
$bstr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
try {
    $key = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($bstr).Trim()
} finally {
    [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr)
}
if (-not $key) { Write-Host 'No key entered; .env unchanged.'; exit 1 }
$envPath = Join-Path $PSScriptRoot '..\.env'
$lines = Get-Content $envPath | ForEach-Object { if ($_ -like 'OPENROUTER_API_KEY=*') { "OPENROUTER_API_KEY=$key" } else { $_ } }
if (-not ($lines -like 'OPENROUTER_API_KEY=*')) { $lines = @($lines) + "OPENROUTER_API_KEY=$key" }  # .env made from the old Groq example
Set-Content -Path $envPath -Value $lines -Encoding ascii
Write-Host 'Saved OPENROUTER_API_KEY to .env (value not shown). Tell Claude: done.'
