param([Parameter(ValueFromRemainingArguments=$true)][string[]]$CliArgs)
$ErrorActionPreference='Stop'
$env:PLAYWRIGHT_MCP_OUTPUT_DIR='output/playwright'
$cli='C:\Users\c\AppData\Local\npm-cache\_npx\31e32ef8478fbf80\node_modules\@playwright\cli\playwright-cli.js'
@{time=(Get-Date -Format o);argv=$CliArgs}|ConvertTo-Json -Compress|Add-Content -LiteralPath '.\artifacts\browser-cli.log' -Encoding utf8
$out=& 'D:\software\node.exe' $cli '-s=oslab-strict-side-1208' @CliArgs 2>&1
$code=$LASTEXITCODE
$out|Tee-Object -FilePath '.\artifacts\browser-cli.log' -Append
if($code -ne 0){exit $code}
