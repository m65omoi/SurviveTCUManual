# One-command rebuild & publish GitBook (HonKit) preview to gh-pages branch
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

npx honkit build
$bookDir = Join-Path $root "_book"
$dlDir = Join-Path $bookDir "downloads"
New-Item -ItemType Directory -Force -Path $dlDir | Out-Null
Copy-Item (Join-Path $root "SurviveTCUManual.pdf") (Join-Path $dlDir "SurviveTCUManual.pdf") -Force
Copy-Item (Join-Path $root "SurviveTCUManual.epub") (Join-Path $dlDir "SurviveTCUManual.epub") -Force
New-Item -ItemType File -Force -Path (Join-Path $bookDir ".nojekyll") | Out-Null

$remoteUrl = (git remote get-url origin).Trim()
Push-Location $bookDir
try {
    if (Test-Path ".git") { Remove-Item -Recurse -Force ".git" }
    git init -b gh-pages
    git add -A
    git commit -m "docs: publish GitBook preview"
    git remote add origin $remoteUrl
    git push -f origin gh-pages
} finally {
    if (Test-Path ".git") { Remove-Item -Recurse -Force ".git" }
    Pop-Location
}
Write-Host "Published GitBook to gh-pages successfully!"
