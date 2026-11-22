@echo off
REM Mo tunnel HTTPS (can cai cloudflared:  winget install Cloudflare.cloudflared )
cloudflared tunnel --no-autoupdate --url http://localhost:8088
pause
