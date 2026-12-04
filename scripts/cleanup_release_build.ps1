param(
    [Parameter(Mandatory=$true)][string]$WorkspaceRoot,
    [Parameter(Mandatory=$true)][string]$ReportPath
)
$ErrorActionPreference = 'Stop'
$taskRoot = (Resolve-Path -LiteralPath $WorkspaceRoot).ProviderPath.TrimEnd('\')
$gitRoot = (& git -C $taskRoot rev-parse --show-toplevel).Replace('/', '\').TrimEnd('\')
if ($LASTEXITCODE -ne 0 -or $taskRoot -ne $gitRoot) { throw 'Expected an exact Git workspace root' }
$targets = @((Join-Path $taskRoot 'build'), (Join-Path $taskRoot 'sai_companion.egg-info'))
$entries = @()
foreach ($target in $targets) {
    $absolute = [IO.Path]::GetFullPath($target)
    if (-not $absolute.StartsWith($taskRoot + '\', [StringComparison]::OrdinalIgnoreCase)) { throw 'Target escaped workspace' }
    if (-not (Test-Path -LiteralPath $absolute)) { continue }
    $items = @(Get-Item -LiteralPath $absolute) + @(Get-ChildItem -LiteralPath $absolute -Force -Recurse)
    foreach ($item in $items) {
        if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw 'Refusing a reparse point' }
        if (-not $item.PSIsContainer) {
            $relative = $item.FullName.Substring($taskRoot.Length + 1)
            if ($relative.StartsWith('build\lib\sai\')) {
                $source = Join-Path $taskRoot $relative.Substring('build\lib\'.Length)
                if (-not (Test-Path -LiteralPath $source) -or (Get-FileHash -LiteralPath $source).Hash -ne (Get-FileHash -LiteralPath $item.FullName).Hash) { throw 'Build copy differs from retained source' }
            } elseif ($relative -notmatch '^sai_companion\.egg-info\\(PKG-INFO|SOURCES\.txt|dependency_links\.txt|entry_points\.txt|top_level\.txt)$') {
                throw ('Unexpected generated file: ' + $relative)
            }
            $entries += [PSCustomObject]@{path=$relative; bytes=$item.Length; sha256=(Get-FileHash -LiteralPath $item.FullName).Hash}
        }
    }
}
foreach ($entry in $entries) { Remove-Item -LiteralPath (Join-Path $taskRoot $entry.path) }
$remaining = @()
foreach ($target in $targets) {
    if (Test-Path -LiteralPath $target) {
        $directories = @(Get-ChildItem -LiteralPath $target -Force -Recurse -Directory | Sort-Object { $_.FullName.Length } -Descending)
        foreach ($directory in $directories) {
            if (@(Get-ChildItem -LiteralPath $directory.FullName -Force).Count -ne 0) { throw 'Directory not empty' }
            Remove-Item -LiteralPath $directory.FullName
        }
        if (@(Get-ChildItem -LiteralPath $target -Force).Count -ne 0) { throw 'Target not empty' }
        Remove-Item -LiteralPath $target
    }
    if (Test-Path -LiteralPath $target) { $remaining += $target }
}
$report = @{status='PASS'; files_removed=$entries.Count; files=$entries; remaining_targets=$remaining.Count; scope='Only this release workspace build/egg-info; source copies hash-compared; no recursive deletion'}
[IO.File]::WriteAllText($ReportPath, ($report | ConvertTo-Json -Depth 5) + "`n", (New-Object Text.UTF8Encoding($false)))
[PSCustomObject]$report | Select-Object status,files_removed,remaining_targets | ConvertTo-Json -Compress
