@echo off
REM Mo duong HTTPS ra internet. Can cloudflared:  winget install Cloudflare.cloudflared
cloudflared tunnel --no-autoupdate --url http://localhost:8088
pause
