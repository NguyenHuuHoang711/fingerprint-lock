#!/usr/bin/env python3
"""
Smart Water Guardian - Entrypoint Launcher
Runs the complete simulation stack: Embedded MQTT Broker, Anomaly Engine,
Rule Engine, Physics Simulator, and Web Dashboard.
"""
import os
import sys
import uvicorn
import config

BANNER = r"""
========================================================================
   ____                      __     _      __      __            
  / __/______ _  ___ _____  / /_   | | /| / /___ _/ /____  ____  
 _\ \ / __/  ' \/ _ `/ __/ / __/   | |/ |/ / _ `/ __/ -_)/ __/  
/___//_/ /_/_/_/\_,_/_/    \__/    |__/|__/\_,_/\__/\__//_/     
  / ___/_ _____ _________ ___/ (_)__ ____                       
 / (_ / // / _ `/ __/ _ `/ _  / / _ `/ _ \                      
 \___/\_,_/\_,_/_/  \_,_/\_,_/_/\_,_/_//_/                      
========================================================================
 Nhà An Toàn: cửa vân tay + giám sát nguồn nước, một hub, một app
========================================================================
 [App]                -> http://localhost:8088  (dien thoai: http://<IP may>:8088)
 [ESP32 cua]          -> HTTP /scan /poll /ack cung cong 8088
 [ESP32 nuoc]         -> MQTT 1883, topic water/telemetry
========================================================================
"""

def main():
    if not os.path.exists(config.HUB_CONFIG_PATH):
        print("Chua co", config.HUB_CONFIG_PATH, "- chay:  python tools/setup.py")
        sys.exit(1)
    print(BANNER)
    print(f"Starting server on {config.SERVER_HOST}:{config.SERVER_PORT}...")
    try:
        uvicorn.run(
            "server.app:app",
            host=config.SERVER_HOST,
            port=config.SERVER_PORT,
            log_level="warning",
            reload=False,
            # KHONG tin X-Forwarded-For: can IP that cua ket noi de phan biet LAN va tunnel cloudflared
            proxy_headers=False
        )
    except KeyboardInterrupt:
        print("\n[INFO] Smart Water Guardian stopped by user.")
        sys.exit(0)


if __name__ == "__main__":
    main()
