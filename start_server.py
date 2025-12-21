"""
資產管理系統 - 啟動伺服器
同時支援桌面版 (Streamlit) 和手機版 (PWA)
"""
import subprocess
import threading
import webbrowser
import time
import http.server
import socketserver
import os

# 切換到專案目錄
os.chdir(os.path.dirname(os.path.abspath(__file__)))

def start_streamlit():
    """啟動 Streamlit 伺服器 (桌面版)"""
    print("🖥️ 啟動 Streamlit 桌面版 (port 8501)...")
    subprocess.run([
        "streamlit", "run", "streamlit_dashboard.py",
        "--server.port", "8501",
        "--server.headless", "true"
    ])

def start_pwa_server():
    """啟動 PWA 靜態伺服器 (手機版)"""
    PORT = 8080
    Handler = http.server.SimpleHTTPRequestHandler

    with socketserver.TCPServer(("", PORT), Handler) as httpd:
        print(f"📱 啟動 PWA 手機版伺服器 (port {PORT})...")
        print(f"   本機訪問: http://localhost:{PORT}")
        print(f"   手機訪問: http://<你的IP>:{PORT}")
        httpd.serve_forever()

if __name__ == "__main__":
    print("=" * 50)
    print("資產管理系統")
    print("=" * 50)
    print()

    # 啟動 Streamlit (背景執行)
    streamlit_thread = threading.Thread(target=start_streamlit, daemon=True)
    streamlit_thread.start()

    # 啟動 PWA 伺服器 (背景執行)
    pwa_thread = threading.Thread(target=start_pwa_server, daemon=True)
    pwa_thread.start()

    time.sleep(3)

    # 開啟入口頁面
    print()
    print("✅ 伺服器已啟動!")
    print("   入口頁面: http://localhost:8080")
    print("   桌面版:   http://localhost:8501")
    print("   手機版:   http://localhost:8080/mobile.html")
    print()
    print("按 Ctrl+C 停止伺服器")

    webbrowser.open("http://localhost:8080")

    # 保持運行
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        print("\n伺服器已停止")
