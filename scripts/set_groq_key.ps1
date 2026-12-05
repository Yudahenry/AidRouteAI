# Writes GROQ_API_KEY into the repo's .env from hidden keyboard input. The key is never echoed.
# Usage (from the repo root):  & .\scripts\set_groq_key.ps1
$secure = Read-Host 'Paste your Groq API key (input hidden), then press Enter' -AsSecureString
$bstr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
try {
    $key = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($bstr).Trim()
} finally {
    [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr)
}
if (-not $key) { Write-Host 'No key entered; .env unchanged.'; exit 1 }
$envPath = Join-Path $PSScriptRoot '..\.env'
$lines = Get-Content $envPath | ForEach-Object { if ($_ -like 'GROQ_API_KEY=*') { "GROQ_API_KEY=$key" } else { $_ } }
Set-Content -Path $envPath -Value $lines -Encoding ascii
Write-Host 'Saved GROQ_API_KEY to .env (value not shown). Tell Claude: done.'
